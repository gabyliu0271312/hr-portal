import { createServer } from 'node:http'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'
import vue from '@vitejs/plugin-vue'

const root = fileURLToPath(new URL('../', import.meta.url)).replaceAll('\\','/').replace(/^[a-z]:/, s=>s.toUpperCase())
const us2 = process.argv[2] === '--us2'
const rows = us2 || process.argv[2] === '--s1'
const live = rows || process.argv[2] === '--live'
const entry = `
import { createApp, h } from 'vue'
import { createRouter, createWebHistory, RouterView } from 'vue-router'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import '@/styles/index.css'
import Layout from '@/layouts/Default.vue'
import Roles from '@/views/system/Roles.vue'
import { useUserStore } from '@/stores/user'
import { api } from '@/api/client'

const access = location.pathname === '/roles'
const admin = access && !location.search.includes('readonly')
const menus = [{id:1,code:'people.app',label:'合成花名册',parent_id:null}, {id:2,code:'data.view',label:'数据查看',parent_id:null}]
const role = {id:1,name:'甲组合成角色',description:'S1',is_active:true,user_count:1,menu_count:1,ai_capability_ids:[],identity_switch_generation:0,mcp_access:false,
  menus:[{menu_id:1,scope_dimension:'org',can_view:true,can_create:false,can_update:false,can_delete:false,can_export:false}]}
const original = JSON.stringify(role.menus)
const address = 'https://portal.test/mcp'
const grants = [{grant_id:'sample',client_name:'合成客户端',scope:'hr.read',status:'active',confirmed_at:'2026-12-17T09:00:00+08:00',expires_at:'2026-12-17T11:00:00+08:00',last_used_at:'2026-12-17T09:31:00+08:00'}]
let attempts = 0
api.defaults.adapter = async config => {
  const {method,url} = config
  let data
  if(method==='get') {
    if(url==='/roles') data={items:[role],total:1}
    else if(url==='/roles/1') data=role
    else if(url==='/menus') data=menus
    else if(url==='/performance/identity-switch/capability') data={generation:0,others_enabled:false}
    else if(url==='/me/mcp/grants') data={eligible:location.pathname!=='/disabled',address:location.pathname==='/disabled'?null:address,grants}
    else if(url==='/me/mcp/requests/s1') data={display_name:'合成甲',client_name:'合成客户端',resource:address,scope:'hr.read',csrf:'sample-nonce'}
    else if(url.startsWith('/me/mcp/')) throw Error('invalid request')
    else data=[]
  } else if(method==='put' && url==='/roles/1' && admin) {
    const body=JSON.parse(config.data)
    if(JSON.stringify(body.menus)!==original || typeof body.mcp_access!=='boolean') throw Error('changed other permissions')
    role.mcp_access=body.mcp_access
    document.body.dataset.access=String(body.mcp_access)
    data=role
  } else if(method==='delete' && url==='/me/mcp/grants/sample') {
    attempts++
    document.body.dataset.attempts=String(attempts)
    if(location.pathname==='/retry' && attempts===1) throw Error('simulated failure')
    grants[0].status='revoked'
    data=null
  } else if(method==='post' && url==='/me/mcp/requests/s1') {
    const body=JSON.parse(config.data)
    if(body.csrf!=='sample-nonce'||typeof body.approve!=='boolean') throw Error('unexpected proof')
    data={redirect_uri:location.origin+(body.approve?'/accepted':'/cancelled')}
  } else throw Error('unexpected operation')
  return {data:structuredClone(data),status:200,statusText:'OK',headers:{},config}
}
const router=createRouter({history:createWebHistory(),routes:[{path:'/',component:Layout,children:[
  {path:'roles',component:Roles},{path:':pathMatch(.*)*',component:{render:()=>h('p','S1 合成界面验收')}}]}]})
const app=createApp({render:()=>h(RouterView)})
app.use(createPinia()).use(ElementPlus)
const store=useUserStore()
store.user={id:admin?3:1,display_name:admin?'合成管理员':'合成甲'}
store.roles=[admin?'合成管理':'合成成员']
store.menus=[{id:10,code:'system.roles',label:'角色配置',parent_id:null,can_update:admin,can_create:admin}]
app.use(router)
await router.isReady()
app.mount('#app')
`
const { output } = await build({
  root, envFile: false, configFile: false, publicDir: false, logLevel: 'error',
  define: { 'import.meta.env.VITE_MCP_SANDBOX': JSON.stringify('022-synthetic') },
  resolve: {dedupe:['pinia','vue','vue-router','@vue/runtime-core','@vue/runtime-dom','@vue/reactivity','element-plus'],alias: [{find:/^@\/(?:router|components\/(?:GlobalAiAssistant|app-switcher\/AppSwitcher)\.vue)$/, replacement:'unused022'}, {find:'@',replacement:root+'src'}]},
  plugins: [vue(), {
    name:'synthetic-entry',
    resolveId(id) {
      if(id==='mcp-fixture') return '\0fixture'
      if(id==='unused022') return '\0unused'
    },
    load(id) {
      if(id==='\0fixture') return entry
      if(id==='\0unused') return 'export default {render:()=>null}'
    }
  }],
  build: {target:'esnext',write:false,minify:false,cssCodeSplit:false,rollupOptions:{input:live ? root+'scripts/mcp-live-entry.mjs' : 'mcp-fixture',output:{inlineDynamicImports:true}}}
})
const files = new Map(output.map(file=>['/'+file.fileName,file]))
const html = `<!doctype html><html lang="zh"><meta charset="utf-8"><link rel="icon" href="data:,"><title>合成界面验收</title><link rel="stylesheet" href="/${output.find(f=>f.fileName.endsWith('.css')).fileName}"><div id="app"></div><script type="module" src="/${output.find(f=>f.isEntry).fileName}"></script></html>`
const port = live ? 32109 : 42230
const host = '127.0.0.1:'+port
let relay, worker
const server = createServer(async (req,res)=>{
  res.setHeader('Cache-Control','no-store')
  res.setHeader('Referrer-Policy','no-referrer')
  res.setHeader('X-Content-Type-Options','nosniff')
  res.setHeader('Cross-Origin-Resource-Policy','same-origin')
  if(req.headers.host!==host || req.headers.authorization || req.headers['x-app-switch-session']) return res.writeHead(403).end()
  if(live && req.url==='/bridge' && req.method==='POST') {
    if(req.headers.origin!=='http://'+host || req.headers['sec-fetch-site']!=='same-origin' ||
       req.headers['content-type']!=='application/json' || !(Number(req.headers['content-length'])<=16384)) return res.writeHead(403).end()
    try {
      const chunks=[]
      for await (const chunk of req) chunks.push(chunk)
      const message=JSON.parse(Buffer.concat(chunks).toString())
      const [status,data]=await relay(message)
      return res.writeHead(status,{'Content-Type':'application/json'}).end(status===204 ? undefined : JSON.stringify(data))
    } catch { return res.writeHead(502).end() }
  }
  if(req.method!=='GET') return res.writeHead(403).end()
  const path=req.url.split('?')[0]
  const file=files.get(path)
  res.setHeader('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"+(live ? "; connect-src 'self'" : ''))
  if(file) return res.writeHead(200,{'Content-Type':file.type==='chunk'?'text/javascript':'text/css'}).end(file.code??file.source)
  if(!live && (path==='/accepted'||path==='/cancelled')) return res.writeHead(200,{'Content-Type':'text/plain'}).end(path.slice(1))
  if(!(live ? ['/','/roles','/callback'] : ['/','/roles','/retry','/disabled']).includes(path)) return res.writeHead(404).end()
  res.writeHead(200,{'Content-Type':'text/html;charset=utf-8'}).end(html)
})
function stop() {
  server.close()
  worker?.stdin.end()
}
if(live) {
  const { spawn }=await import('node:child_process')
  const { createInterface }=await import('node:readline')
  const args = ['../backend/tests/mcp/run_phase1.sh', 'MCP022-FVkPY3mX', us2 ? 'us2-live' : rows ? 's1-live' : 'bridge']
  worker=spawn('C:/Program Files/Git/bin/bash.exe', args,
    {cwd:root,stdio:['pipe','pipe','inherit'],windowsHide:true})
  worker.once('exit',()=>server.close())
  worker.stdin.on('error',stop)
  const lines=createInterface({input:worker.stdout})[Symbol.asyncIterator]()
  const read=async()=> (await lines.next()).value
  if(await read()!==(us2 ? 'READY-US2' : rows ? 'READY-S1' : 'READY')) { stop(); throw Error('S1 bridge unavailable') }
  const pending=[]
  relay=message=>new Promise((resolve,reject)=>{
    if(pending.length>=12 || !worker.stdin.writable) return reject()
    pending.push({resolve,reject})
    worker.stdin.write(JSON.stringify(message)+'\n')
  })
  ;(async()=>{
    try {
      let line
      while((line=await read())!==undefined) {
        if(line==='CLOSED') {console.log('S1 isolated service closed'); break}
        const answer=JSON.parse(line)
        if(!Array.isArray(answer)||answer.length!==2) break
        pending.shift().resolve(answer)
      }
    } finally {
      stop()
      pending.splice(0).forEach(item=>item.reject())
    }
  })()
  for(const signal of ['SIGINT','SIGTERM']) process.once(signal,stop)
}
server.on('error',err=>{stop();console.error(err.code);process.exitCode=1})
server.listen(port,'127.0.0.1',()=>console.log(live ? 'S1 live ready' : 'S1 browser fixture ready'))
server.setTimeout(live ? 30000 : 10000)
setTimeout(stop,live ? 1800000 : 900000).unref()
