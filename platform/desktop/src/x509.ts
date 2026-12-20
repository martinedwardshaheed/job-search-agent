/**
 * A minimal self-signed X.509 v3 certificate (ECDSA P-256 / SHA-256) for the phone view's TLS.
 * Only what TLS needs: subject = issuer = CN, validity, the key, and a subjectAltName with the one
 * IP address the server listens on. The phone pins it by its SHA-256 fingerprint, shown in the Desk.
 */
import { createPrivateKey, generateKeyPairSync, randomBytes, sign, X509Certificate } from 'node:crypto';

const len = (n: number) => (n < 0x80 ? Buffer.from([n]) : n < 0x100 ? Buffer.from([0x81, n]) : Buffer.from([0x82, n >> 8, n & 0xff]));
const tlv = (tag: number, body: Buffer) => Buffer.concat([Buffer.from([tag]), len(body.length), body]);
const seq = (...items: Buffer[]) => tlv(0x30, Buffer.concat(items));
const oid = (dotted: string) => {
  const [a, b, ...rest] = dotted.split('.').map(Number);
  const out = [40 * a + b];
  for (const n of rest) {
    const bytes = [n & 0x7f];
    for (let v = n >> 7; v > 0; v >>= 7) bytes.unshift((v & 0x7f) | 0x80);
    out.push(...bytes);
  }
  return tlv(0x06, Buffer.from(out));
};
const utcTime = (d: Date) => tlv(0x17, Buffer.from(d.toISOString().replace(/[-:T]/g, '').slice(2, 14) + 'Z', 'ascii'));
const name = (cn: string) => seq(tlv(0x31, seq(oid('2.5.4.3'), tlv(0x0c, Buffer.from(cn, 'utf8')))));

export interface SelfSigned { key: string; cert: string; fingerprint: string; }

/** Creates a key and a certificate for `ip`, valid from an hour ago for `days` days. */
export function selfSigned(ip: string, days = 365, cn = 'The Desk phone view'): SelfSigned {
  const octets = ip.split('.').map(Number);
  if (octets.length !== 4 || octets.some((o) => !Number.isInteger(o) || o < 0 || o > 255)) throw new Error('PHONE_ADDRESS_INVALID');
  const { privateKey, publicKey } = generateKeyPairSync('ec', { namedCurve: 'P-256' });
  const serial = randomBytes(16); serial[0] &= 0x7f; serial[0] |= 0x01;       // positive, no leading zero
  const algorithm = seq(oid('1.2.840.10045.4.3.2'));                          // ecdsa-with-SHA256
  const now = Date.now();
  const san = seq(oid('2.5.29.17'), tlv(0x04, seq(tlv(0x87, Buffer.from(octets)))));
  const tbs = seq(
    tlv(0xa0, tlv(0x02, Buffer.from([2]))),                                    // v3
    tlv(0x02, serial), algorithm, name(cn),
    seq(utcTime(new Date(now - 3600e3)), utcTime(new Date(now + days * 864e5))),
    name(cn), publicKey.export({ type: 'spki', format: 'der' }) as Buffer,
    tlv(0xa3, seq(san)),
  );
  const signature = sign('sha256', tbs, privateKey);
  const der = seq(tbs, algorithm, tlv(0x03, Buffer.concat([Buffer.from([0]), signature])));
  const cert = `-----BEGIN CERTIFICATE-----\n${der.toString('base64').replace(/.{64}/g, '$&\n').replace(/\n$/, '')}\n-----END CERTIFICATE-----\n`;
  const parsed = new X509Certificate(cert);
  if (!parsed.verify(publicKey)) throw new Error('PHONE_CERTIFICATE_INVALID');
  return { key: privateKey.export({ type: 'pkcs8', format: 'pem' }) as string, cert, fingerprint: parsed.fingerprint256 };
}

/** The certificate still matches its key and address and has at least a day left. */
export function stillValid(s: SelfSigned, ip: string): boolean {
  try {
    const c = new X509Certificate(s.cert);
    return c.checkPrivateKey(createPrivateKey(s.key)) && c.checkIP(ip) === ip && Date.parse(c.validTo) - Date.now() > 864e5;
  } catch { return false; }
}
