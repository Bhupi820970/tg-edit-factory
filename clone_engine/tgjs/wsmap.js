const {PromisedWebSockets}=require('telegram/extensions');
const map=ip=>{if(/\.web\.telegram\.org$/.test(ip))return ip;if(ip.startsWith('91.108.56.'))return 'flora.web.telegram.org';
 if(ip==='149.154.175.100'||ip==='149.154.175.101')return 'aurora.web.telegram.org';if(ip.startsWith('149.154.175.'))return 'pluto.web.telegram.org';
 if(ip==='149.154.167.91'||ip==='149.154.167.92')return 'vesta.web.telegram.org';if(ip.startsWith('149.154.16'))return 'venus.web.telegram.org';return ip};
const o=PromisedWebSockets.prototype.getWebSocketLink;PromisedWebSockets.prototype.getWebSocketLink=function(ip,port,t){return o.call(this,map(ip),443,t)};
module.exports=map;
