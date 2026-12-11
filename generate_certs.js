// Node.js script to generate a standard compliant Root CA certificate and
// Server Certificate signed by the Root CA with Subject Alternative Names for LAN IP & localhost.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const os = require('os');

// DER encoding helpers
function encodeLength(len) {
  if (len < 128) {
    return Buffer.from([len]);
  }
  const bytes = [];
  let temp = len;
  while (temp > 0) {
    bytes.unshift(temp & 0xff);
    temp >>= 8;
  }
  return Buffer.from([0x80 | bytes.length, ...bytes]);
}

function tag(tagByte, content) {
  const buf = Buffer.isBuffer(content) ? content : Buffer.from(content);
  return Buffer.concat([Buffer.from([tagByte]), encodeLength(buf.length), buf]);
}

function sequence(...items) {
  return tag(0x30, Buffer.concat(items));
}

function set(...items) {
  return tag(0x31, Buffer.concat(items));
}

function integer(numOrBuf) {
  if (Buffer.isBuffer(numOrBuf)) {
    // If highest bit is 1, prepend 0x00 for positive integer in DER
    if (numOrBuf[0] & 0x80) {
      return tag(0x02, Buffer.concat([Buffer.from([0x00]), numOrBuf]));
    }
    return tag(0x02, numOrBuf);
  }
  let hex = numOrBuf.toString(16);
  if (hex.length % 2 !== 0) hex = '0' + hex;
  const buf = Buffer.from(hex, 'hex');
  if (buf[0] & 0x80) {
    return tag(0x02, Buffer.concat([Buffer.from([0x00]), buf]));
  }
  return tag(0x02, buf);
}

function bitString(buf) {
  // 0 unused bits
  return tag(0x03, Buffer.concat([Buffer.from([0x00]), buf]));
}

function octetString(buf) {
  return tag(0x04, buf);
}

function oid(oidStr) {
  const parts = oidStr.split('.').map(x => parseInt(x, 10));
  const bytes = [40 * parts[0] + parts[1]];
  for (let i = 2; i < parts.length; i++) {
    let val = parts[i];
    const sub = [];
    sub.push(val & 0x7f);
    val >>= 7;
    while (val > 0) {
      sub.unshift(0x80 | (val & 0x7f));
      val >>= 7;
    }
    bytes.push(...sub);
  }
  return tag(0x06, Buffer.from(bytes));
}

function utf8String(str) {
  return tag(0x0c, Buffer.from(str, 'utf8'));
}

function printableString(str) {
  return tag(0x13, Buffer.from(str, 'ascii'));
}

function utcTime(date) {
  const y = date.getUTCFullYear().toString().slice(-2);
  const m = String(date.getUTCMonth() + 1).padStart(2, '0');
  const d = String(date.getUTCDate()).padStart(2, '0');
  const h = String(date.getUTCHours()).padStart(2, '0');
  const min = String(date.getUTCMinutes()).padStart(2, '0');
  const s = String(date.getUTCSeconds()).padStart(2, '0');
  return tag(0x17, Buffer.from(`${y}${m}${d}${h}${min}${s}Z`, 'ascii'));
}

function bool(val) {
  return tag(0x01, Buffer.from([val ? 0xff : 0x00]));
}

const OIDS = {
  sha256WithRSAEncryption: '1.2.840.113549.1.1.11',
  commonName: '2.5.4.3',
  organizationName: '2.5.4.10',
  organizationalUnitName: '2.5.4.11',
  basicConstraints: '2.5.29.19',
  keyUsage: '2.5.29.15',
  extKeyUsage: '2.5.29.37',
  serverAuth: '1.3.6.1.5.5.7.3.1',
  subjectAltName: '2.5.29.17',
  subjectKeyIdentifier: '2.5.29.14',
  authorityKeyIdentifier: '2.5.29.35',
};

function algorithmIdentifier() {
  return sequence(oid(OIDS.sha256WithRSAEncryption), tag(0x05, Buffer.alloc(0)));
}

function buildName(attributes) {
  const sets = attributes.map(([attrOid, val]) =>
    set(sequence(oid(attrOid), utf8String(val)))
  );
  return sequence(...sets);
}

function toPem(label, derBuffer) {
  const base64 = derBuffer.toString('base64');
  const lines = base64.match(/.{1,64}/g) || [];
  return `-----BEGIN ${label}-----\n${lines.join('\n')}\n-----END ${label}-----\n`;
}

// Generates Root CA and Server Cert
function generateCerts(outDir = __dirname) {
  console.log('Generating 2048-bit RSA Root CA key...');
  const caKeys = crypto.generateKeyPairSync('rsa', {
    modulusLength: 2048,
    publicKeyEncoding: { type: 'spki', format: 'der' },
    privateKeyEncoding: { type: 'pkcs8', format: 'pem' }
  });

  const caSpki = caKeys.publicKey; // der
  const caKeyId = crypto.createHash('sha1').update(caSpki).digest();

  // Root CA Certificate
  const caSerial = crypto.randomBytes(16);
  caSerial[0] &= 0x7f; // positive

  const caNow = new Date();
  const caExpire = new Date(caNow.getTime() + 10 * 365 * 24 * 3600 * 1000); // 10 years

  const caName = buildName([
    [OIDS.commonName, 'Meeting Intelligence Local Root CA'],
    [OIDS.organizationName, 'Meeting Intelligence'],
    [OIDS.organizationalUnitName, 'Local CA for Mobile & Dev Testing']
  ]);

  // Root CA extensions
  // 1. BasicConstraints: Critical, CA:TRUE
  const caBasicConstraints = octetString(sequence(bool(true)));
  // 2. KeyUsage: Critical, digitalSignature (bit 0), keyCertSign (bit 5), cRLSign (bit 6) => 0b10000110 = 0x86, 1 unused bit -> 0x06 unused or 0b00000110
  // bit string for key usage: [unused bits, bytes]
  // In X.509: bit 0 = 0x80, bit 1 = 0x40, bit 5 = 0x04, bit 6 = 0x02 => 0x86 (unused bits = 1)
  const caKeyUsage = octetString(tag(0x03, Buffer.from([0x01, 0x86])));
  // 3. SubjectKeyIdentifier
  const caSki = octetString(octetString(caKeyId));

  const caExtensionsList = sequence(
    sequence(oid(OIDS.basicConstraints), bool(true), caBasicConstraints),
    sequence(oid(OIDS.keyUsage), bool(true), caKeyUsage),
    sequence(oid(OIDS.subjectKeyIdentifier), caSki)
  );

  const caTbs = sequence(
    tag(0xa0, integer(2)), // v3
    integer(caSerial),
    algorithmIdentifier(),
    caName, // issuer
    sequence(utcTime(caNow), utcTime(caExpire)), // validity
    caName, // subject
    caSpki, // subjectPublicKeyInfo
    tag(0xa3, caExtensionsList) // extensions
  );

  const caSigner = crypto.createSign('SHA256');
  caSigner.update(caTbs);
  const caSig = caSigner.sign(caKeys.privateKey);

  const caCertDer = sequence(caTbs, algorithmIdentifier(), bitString(caSig));
  const caCertPem = toPem('CERTIFICATE', caCertDer);

  // Validate CA with Node crypto
  const parsedCA = new crypto.X509Certificate(caCertDer);
  console.log('Root CA generated:', parsedCA.subject, 'Valid until:', parsedCA.validTo);

  // --- Server Certificate ---
  console.log('Generating 2048-bit RSA Server key...');
  const serverKeys = crypto.generateKeyPairSync('rsa', {
    modulusLength: 2048,
    publicKeyEncoding: { type: 'spki', format: 'der' },
    privateKeyEncoding: { type: 'pkcs8', format: 'pem' }
  });

  const serverSpki = serverKeys.publicKey;
  const serverKeyId = crypto.createHash('sha1').update(serverSpki).digest();

  const serverSerial = crypto.randomBytes(16);
  serverSerial[0] &= 0x7f;

  const serverExpire = new Date(caNow.getTime() + 2 * 365 * 24 * 3600 * 1000); // 2 years

  const serverSubject = buildName([
    [OIDS.commonName, '10.56.12.166'],
    [OIDS.organizationName, 'Meeting Intelligence'],
    [OIDS.organizationalUnitName, 'Development Server']
  ]);

  // Server SAN extension
  // GeneralNames ::= SEQUENCE OF GeneralName
  // GeneralName ::= CHOICE {
  //   dNSName [2] IA5String,
  //   iPAddress [7] OCTET STRING
  // }
  const sanList = [];
  // DNS: localhost
  sanList.push(tag(0x82, Buffer.from('localhost', 'ascii')));
  
  // Discover and add all active IPv4 addresses + 127.0.0.1 + 10.56.12.166
  const ipSet = new Set(['127.0.0.1', '10.56.12.166']);
  const ifaces = os.networkInterfaces();
  for (const name of Object.keys(ifaces)) {
    for (const net of ifaces[name]) {
      if (net.family === 'IPv4' && net.address) {
        ipSet.add(net.address);
      }
    }
  }

  for (const ipStr of ipSet) {
    const octets = ipStr.split('.').map(x => parseInt(x, 10));
    if (octets.length === 4 && octets.every(o => !isNaN(o) && o >= 0 && o <= 255)) {
      sanList.push(tag(0x87, Buffer.from(octets)));
    }
  }

  const sanDer = sequence(...sanList);
  const serverSanExt = octetString(sanDer);

  // Server BasicConstraints: CA:FALSE
  const serverBcExt = octetString(sequence()); // empty sequence for leaf cert
  // Server KeyUsage: digitalSignature (0x80), keyEncipherment (0x20) => 0xa0, 5 unused bits
  const serverKuExt = octetString(tag(0x03, Buffer.from([0x05, 0xa0])));
  // Server ExtendedKeyUsage: serverAuth
  const serverEkuExt = octetString(sequence(oid(OIDS.serverAuth)));
  // Server SubjectKeyIdentifier
  const serverSkiExt = octetString(octetString(serverKeyId));
  // Server AuthorityKeyIdentifier: [0] KeyIdentifier
  const serverAkiExt = octetString(sequence(tag(0x80, caKeyId)));

  const serverExtensionsList = sequence(
    sequence(oid(OIDS.basicConstraints), bool(true), serverBcExt),
    sequence(oid(OIDS.keyUsage), bool(true), serverKuExt),
    sequence(oid(OIDS.extKeyUsage), serverEkuExt),
    sequence(oid(OIDS.subjectAltName), serverSanExt),
    sequence(oid(OIDS.subjectKeyIdentifier), serverSkiExt),
    sequence(oid(OIDS.authorityKeyIdentifier), serverAkiExt)
  );

  const serverTbs = sequence(
    tag(0xa0, integer(2)), // v3
    integer(serverSerial),
    algorithmIdentifier(),
    caName, // issuer is CA
    sequence(utcTime(caNow), utcTime(serverExpire)),
    serverSubject,
    serverSpki,
    tag(0xa3, serverExtensionsList)
  );

  const serverSigner = crypto.createSign('SHA256');
  serverSigner.update(serverTbs);
  const serverSig = serverSigner.sign(caKeys.privateKey); // Signed by CA private key!

  const serverCertDer = sequence(serverTbs, algorithmIdentifier(), bitString(serverSig));
  const serverCertPem = toPem('CERTIFICATE', serverCertDer);

  // Validate server cert
  const parsedServer = new crypto.X509Certificate(serverCertDer);
  console.log('Server Cert generated:', parsedServer.subject);
  console.log('Server Cert SANs:', parsedServer.subjectAltName);
  console.log('Server Cert verified by CA?', parsedServer.verify(parsedCA.publicKey));

  // Write files
  fs.mkdirSync(outDir, { recursive: true });
  fs.writeFileSync(path.join(outDir, 'ca.crt'), caCertDer); // Binary DER for Android CA install
  fs.writeFileSync(path.join(outDir, 'ca.pem'), caCertPem); // PEM format
  fs.writeFileSync(path.join(outDir, 'cert.pem'), serverCertPem); // Server cert PEM
  fs.writeFileSync(path.join(outDir, 'key.pem'), serverKeys.privateKey); // Server key PEM

  // Also publish to frontend/public for easy direct mobile download
  const publicDir = path.join(outDir, 'public');
  fs.mkdirSync(publicDir, { recursive: true });
  fs.writeFileSync(path.join(publicDir, 'ca.crt'), caCertDer);
  fs.writeFileSync(path.join(publicDir, 'ca.pem'), caCertPem);

  console.log('Certificate files written to:', outDir);
  console.log('- ca.crt: Root CA binary certificate (install this on your phone/PC as trusted CA)');
  console.log('- ca.pem: Root CA PEM certificate');
  console.log('- cert.pem: Server certificate (with SAN for 10.56.12.166 & localhost)');
  console.log('- key.pem: Server private key');
  console.log('- public/ca.crt & public/ca.pem: Published for direct download from mobile browser');
}

generateCerts(path.resolve(__dirname, 'frontend'));
