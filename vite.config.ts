import { defineConfig } from 'vite'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const catalog = JSON.parse(readFileSync('service/topics.json', 'utf8'))
const phrases = JSON.parse(readFileSync('service/phrases.json', 'utf8'))
const verbs = JSON.parse(readFileSync('service/phrasal.json', 'utf8'))
const drawings = ['📚', ...catalog.topics.concat(phrases, verbs).map((s:{icon:string})=>s.icon), ...Object.values(catalog.icons)]
const filenames = new Set<string>(drawings.map((s:string)=>
  [...s].map(ch=>ch.codePointAt(0)!.toString(16)).join('-')+'.svg'
))
const art = (name:string)=>readFileSync(resolve('node_modules/@twemoji/svg',name))
export default defineConfig({
  // A phone may show Mini Apps with a system browser that has not been updated for years.
  build: { target: ['chrome87', 'safari14'] },
  server: { proxy: { '/api': 'http://127.0.0.1:8000', '/audio': 'http://127.0.0.1:8000' } },
  plugins: [{
    // A stylesheet that is still loading holds back the first picture and every script.
    // The launch screen travels inside the page, and telegram-ready.js brings the rest.
    // data-src and data-href keep both files visible to the release check of the page.
    name:'light-start',
    transformIndexHtml:{ order:'pre', handler(html) {
      const link = '<link rel="stylesheet" href="/src/launch.css">'
      if (!html.includes(link)) throw new Error('The page has lost its launch screen')
      return html.replace(link,()=>`<style>${readFileSync('src/launch.css','utf8')}</style>`)
    } }
  },{
    name:'light-start-files',
    apply:'build',
    transformIndexHtml:{ order:'post', handler(html) {
      const files:string[] = []
      const page = html.replace(/\s*<(?:script type="module"|link rel="stylesheet") crossorigin (?:src|href)="(\/assets\/[^"]+)">(?:<\/script>)?/g,
        (_,file:string)=>{ files.push(file); return '' })
      if (files.map(f=>f.split('.').pop()).sort().join()!=='css,js') throw new Error('Unexpected files of the app: '+files)
      return page.replace('<div id="launch-screen"',`<div id="launch-screen" ${files.map(f=>`data-${f.endsWith('.js')?'src':'href'}="${f}"`).join(' ')}`)
    } }
  },{
    name:'topic-pictures',
    apply:'build',
    generateBundle() {
      for (const name of filenames) {
        this.emitFile({ type:'asset', fileName:'pictures/'+name, source:art(name) })
      }
    }
  },{
    name:'topic-dev',
    configureServer(server){
      server.middlewares.use('/pictures/',(req,res,next)=>{
        const name=req.url?.slice(1)
        if(!name || !filenames.has(name)) return next()
        res.setHeader('Content-Type','image/svg+xml')
        res.end(art(name))
      })
    }
  }]
})
