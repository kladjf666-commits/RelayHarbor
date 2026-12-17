// Leave Clash's mode, DNS and native policy groups under the subscription's control.
function main(config) {
  const exit = "住宅助手 · 规则出口";
  const relay = "住宅助手 · 中转";
  const front = "住宅助手 · 全局前置";
  const groups = config["proxy-groups"] || [];
  const rules = config.rules || [];
  if (groups.some(g => g.name === exit)) return config;
  const match = rules.find(r => typeof r === "string" && /^(MATCH|FINAL),/.test(r));
  const primary = match && groups.find(g => g.name === match.split(",")[1].trim());
  if (groups.some(g => g.name===front || g.name===relay)) return config;
  if (!primary) return config;
  const upstream = primary.name;
  const proxies = config.proxies || (config.proxies=[]);
  const listeners = config.listeners || (config.listeners=[]);
  // Keep a separate route to the selected GLOBAL node, without recursing into GLOBAL.
  const choices = Array.from(new Set([upstream, ...groups.map(g=>g.name),
    ...proxies.map(p=>p.name), "DIRECT", "REJECT"].filter(n=>n && n!=="GLOBAL")));
  // An include-all group must never dial the local relay as its own first hop.
  for (const g of groups) {
    if (g["include-all"] || g["include-all-proxies"]) {
      g["exclude-filter"] = [g["exclude-filter"], "^"+relay+"$"].filter(Boolean).join("|");
    }
  }
  const saved = {name:front,type:"select",proxies:choices};
  const providers = Object.keys(config["proxy-providers"] || {});
  if (providers.length) saved.use=providers;
  groups.push(saved, {name:exit,type:"select",proxies:[upstream,relay],hidden:true});
  proxies.push({name:relay,type:"http",server:"127.0.0.1",port:18762,udp:false});
  for (const [name,port,proxy] of [
    ["residential-upstream",18760,upstream],
    ["residential-global",18763,front]
  ]) listeners.push({name,type:"http",listen:"127.0.0.1",port,proxy});

  config.rules=rules.map(rule=>{
    if (typeof rule!=="string") return rule;
    const fields=rule.split(",");
    const i=fields.length-(fields[fields.length-1].trim()==="no-resolve"?2:1);
    if (i<1 || fields[i].trim()!==upstream || fields[0]==="SUB-RULE") return rule;
    fields[i]=exit;
    return fields.join(",");
  });
  return config;
}
