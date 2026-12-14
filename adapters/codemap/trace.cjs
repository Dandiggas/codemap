// One local call. Give each request and each call within it a unique ID.
const { appendFileSync } = require('node:fs');
function start(request, span, parent, file, name, input = {}) {
  const target = process.env.CODEMAP_TRACE_FILE;
  if (!target) return result => result;
  const fields = new Set((process.env.CODEMAP_FIELDS || '').split(','));
  const visible = key => fields.has(key) && !/password|passwd|secret|session|cookie|token|auth|accesskey|privatekey|apikey|credential|signature/i.test(key.replace(/[^a-z]/gi,''));
  function send(event) {
    try {
      const line = JSON.stringify({request, span, ...event});
      if (Buffer.byteLength(line) < 16384) appendFileSync(target, line + '\n', {mode: 0o600});
    } catch { /* A failed recording must not change the app result. */ }
  }
  function select(value, depth = 0) {
    if (depth >= 5) return '[depth limit]';
    try {
      if (value && typeof value === 'object') {
        const array = Array.isArray(value);
        const keys = array ? Object.keys(value).filter(k => /^\d+$/.test(k)).slice(0,8)
                           : Object.keys(value).filter(visible).slice(0,24);
        const pairs = [];
        for (const key of keys) {
          const prop = Object.getOwnPropertyDescriptor(value,key);
          if (prop && Object.hasOwn(prop,'value')) pairs.push([key,select(prop.value,depth+1)]);
        }
        return array ? pairs.map(pair => pair[1]) : Object.fromEntries(pairs);
      }
      if (typeof value === 'string') return value.slice(0,256);
      if (value === null || ['number','boolean'].includes(typeof value)) return value;
    } catch { /* Ignore objects we cannot inspect safely. */ }
    return '[hidden]';
  }
  const values = select(input);
  send({parent, file, name, input: values});
  const began = performance.now();
  return (result, exception = false) => {
    send({result: visible('return') ? select(result) : null, exception, ms: performance.now() - began});
    return result;
  };
}
module.exports = {start};
