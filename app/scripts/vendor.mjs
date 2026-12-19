import { copyFileSync, mkdirSync } from 'node:fs'
const dir = 'src/static/vendor/'
mkdirSync(dir, { recursive: true })
for (const [file, name] of [
  ['htmx.org/dist/htmx.min.js', 'htmx.js'],
  ['alpinejs/dist/cdn.min.js', 'alpine.js'],
  ['htmx.org/LICENSE', 'htmx-LICENSE.txt']
]) copyFileSync('node_modules/' + file, dir + name)
