// Phase 13.5 — vitest 全局桩。
// api.js 只依赖 localStorage / sessionStorage / window.location，无需 jsdom。
function makeStorage() {
  const map = new Map()
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => { map.set(key, String(value)) },
    removeItem: (key) => { map.delete(key) },
    clear: () => { map.clear() },
    key: (index) => Array.from(map.keys())[index] ?? null,
    get length() { return map.size },
  }
}

globalThis.localStorage = makeStorage()
globalThis.sessionStorage = makeStorage()
globalThis.window = { location: { href: '/' } }
