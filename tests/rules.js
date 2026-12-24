// Static check only. No selectors or network requests.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const apply = new Function(fs.readFileSync(__dirname + '/../macos/legacy/Script.js','utf8') + '\nreturn main;')();
const config = {mode:'rule', dns:{nameserver:['system']}, proxies:[{name:'A'}],
  'proxy-groups':[{name:'main',type:'select',proxies:['A']}],
  rules:['DOMAIN,blocked.example,REJECT','DOMAIN-SUFFIX,cn,DIRECT','MATCH,main']};
const before=JSON.stringify(config);
assert.equal(JSON.stringify(apply(config)),before);
