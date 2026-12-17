// Google Fonts for the knotera checks: fetched once with curl and kept on disk, so screenshots use the real faces and repeated
// runs work offline. Cache: $KNOTERA_FONT_CACHE or <tmp>/knotera-fonts. A fetch that fails throws, and the caller aborts that request.
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto'), {execFileSync} = require('child_process');
const CACHE = process.env.KNOTERA_FONT_CACHE || path.join(os.tmpdir(), 'knotera-fonts');
const UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36';   // asks for woff2
function cachedFont(url) {
  fs.mkdirSync(CACHE, {recursive: true});
  const file = path.join(CACHE, crypto.createHash('sha1').update(url).digest('hex'));
  if (!fs.existsSync(file)) execFileSync('curl', ['-sSf', '--max-time', '30', '-A', UA, '-o', file, url]);
  return file;
}
module.exports = {cachedFont};
