// Run with node tests/rules.js. Only synthetic subscriptions, no live config.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const apply = new Function(fs.readFileSync(__dirname + '/../Script.js','utf8') + '\nreturn main;')();
for (const mode of ['rule','global','direct']) {
  const config = {
    mode, dns:{nameserver:['system']},
    proxies:[{name:'A'}], 'proxy-groups':[{name:'main', type:'select',proxies:['A']}],
    rules:['DOMAIN,blocked.example,REJECT','DOMAIN-SUFFIX,cn,DIRECT',
      'GEOIP,CN,DIRECT','IP-CIDR,192.0.2.0/24,main,no-resolve','MATCH,main']
  };
  const original = JSON.parse(JSON.stringify(config));
  const result=apply(config);
  assert.equal(result.mode,mode);
  assert.deepEqual(result.dns,original.dns);
  assert.deepEqual(result.rules,original.rules.map(x=>x.replace(',main',',住宅助手 · 规则出口')));
  assert.deepEqual(result['proxy-groups'][0],original['proxy-groups'][0]);
  assert.deepEqual(result.listeners.map(i=>[i.port,i.proxy]),[[18760,'main'],[18763,'住宅助手 · 全局前置']]);
  const first=JSON.stringify(result);
  assert.equal(JSON.stringify(apply(result)),first);
}
