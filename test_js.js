const axios = require('axios');
const { HttpsProxyAgent } = require('https-proxy-agent');
const fs = require('fs');

const p = fs.readFileSync('proxie_byte.txt','utf8').split('\n')[0].trim().split(':');
const agent = new HttpsProxyAgent('http://'+p[2]+':'+p[3]+'@'+p[0]+':'+p[1], {rejectUnauthorized:false});
const cookies = JSON.parse(fs.readFileSync('session.json','utf8')).cookies || [];
const cookieStr = cookies.filter(c=>c.domain&&c.domain.includes('psg.fr')).map(c=>c.name+'='+c.value).join('; ');

axios.get('https://billetterie.psg.fr/fr/second/match-foot-masculin-paris-vs-lyon-2/', {
  httpsAgent: agent, timeout: 20000, maxRedirects: 10, validateStatus: null,
  headers: {'Cookie': cookieStr, 'User-Agent': 'Mozilla/5.0 Chrome/124.0.0.0', 'Accept-Language': 'fr'}
}).then(r => {
  console.log('Status:', r.status);
  console.log('Token:', r.data.includes('_token') ? 'OUI' : 'NON');
  console.log('Show:', r.data.includes('data-show') ? 'OUI' : 'NON');
  console.log('WaitingRoom:', r.data.includes('waitingroom') ? 'OUI' : 'NON');
}).catch(e => console.log('Error:', e.message));
"