// Keep each subscription's original selector as the upstream.
function main(config) {
  const group = "住宅助手 · 规则出口", relay = "住宅助手 · 中转";
  const groups = config["proxy-groups"] || [];
  const rules = config.rules || [];
  if (groups.some(g => g.name === group)) return config;
  const primary = groups.find(g => g.type === "select" &&
    rules.some(r => r === "MATCH," + g.name || r === "FINAL," + g.name));
  if (!primary) return config;
  const upstream = primary.name;
  const listeners = config.listeners || (config.listeners=[]);
  listeners.push({name:"residential-upstream",type:"http",listen:"127.0.0.1",port:18760,proxy:upstream});
  (config.proxies || (config.proxies=[])).push({
    name:relay,type:"http",server:"127.0.0.1",port:18762,udp:false
  });
  groups.push({name:group,type:"select",proxies:[upstream,relay],hidden:true});
  // DNS follows the same selector as proxied connections. Bootstrap only
  // proxy hosts separately so that a node never depends on its own tunnel.
  const localDNS = ["https://223.5.5.5/dns-query#DIRECT","https://223.6.6.6/dns-query#DIRECT"];
  const remoteDNS = ["https://1.1.1.1/dns-query#"+group,"https://8.8.8.8/dns-query#"+group];
  const dns = config.dns || (config.dns={});
  delete dns["fallback-filter"];
  delete dns["proxy-server-nameserver-policy"];
  Object.assign(dns, {
    enable:true, "enhanced-mode":"fake-ip","prefer-h3":false,
    "default-nameserver":["223.5.5.5","223.6.6.6"],
    "proxy-server-nameserver":localDNS.slice(),
    "direct-nameserver":localDNS.slice(),
    "direct-nameserver-follow-policy":false,
    "respect-rules":true,
    "nameserver-policy":{"geosite:cn":localDNS.slice(),"+.cn":localDNS.slice(),
      "+.lan":["system"],"+.local":["system"],"+.home.arpa":["system"]},
    nameserver:remoteDNS, fallback:[]
  });
  listeners.push({name:"browser-strict",type:"http",listen:"127.0.0.1",port:18763,proxy:group});
  listeners.push({name:"browser-direct",type:"http",listen:"127.0.0.1",port:18761,proxy:"DIRECT"});
  // The private listener goes straight to the existing group, never back into the chain.
  const result = ["IN-NAME,residential-upstream," + upstream,
    "IN-NAME,browser-strict,"+group,"IN-NAME,browser-direct,DIRECT"];
  for (const rule of rules) {
    if (typeof rule !== "string") {result.push(rule); continue;}
    const fields = rule.split(",");
    const index = fields.length - (fields[fields.length-1] === "no-resolve" ? 2 : 1);
    if (rule === "GEOIP,CN,DIRECT") result.push("GEOSITE,cn,DIRECT");
    if (fields[index] !== upstream) { result.push(rule); continue; }
    fields[index]=group;
    result.push(fields.join(","));
    // If Mihomo skips a non-UDP proxy, don't let the packet fall through to DIRECT.
    fields[index]="REJECT";
    result.push(fields.join(","));
  }
  config.rules=result;
  return config;
}
