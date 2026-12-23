/* Prevent accidental CSP weakening and executable inline scripts in built HTML. */
const fs = require("fs");
const path = require("path");
const site = path.resolve(process.argv[2] || "public");
const policy = fs.readFileSync(path.join(site, "_headers"), "utf8");
const line = policy.split("\n").find(x => /^\s*Content-Security-Policy:/.test(x));
if (!line) throw Error("Missing Content-Security-Policy in built _headers");
const script = (line.match(/(?:^|;)\s*script-src\s+([^;]+)/) || [])[1];
if (!script) throw Error("Missing explicit script-src CSP directive");
if (/unsafe-inline|unsafe-eval|\*/.test(script)) throw Error("Unsafe script-src allowance detected");
if (!/base-uri 'none'/.test(line) || !/object-src 'none'/.test(line)) throw Error("Expected CSP baseline is missing");
console.log("security: strict CSP retained in build output");

// Cloudflare runtime-injected scripts must be inspected in deployed response HTML,
// not bypassed here. This test prevents accidental weakening of the build policy.
