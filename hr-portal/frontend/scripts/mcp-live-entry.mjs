import { createApp, h, ref } from 'vue'
import { createRouter, createWebHistory, RouterView } from 'vue-router'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import '@/styles/index.css'
import Layout from '@/layouts/Default.vue'
import Roles from '@/views/system/Roles.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import UiTable from '@/components/ui/UiTable.vue'

const page = ref(null)
const connected = ref(false)
const columns = [{key:'employee_ref',label:'合成编号',width:140},{key:'position',label:'岗位',fill:true},{key:'hire_date',label:'入职日期',width:180}]
async function readPage() {
  const data = await call('page')
  page.value = data
  status.value = `本页 ${data.rows.length} 行 · ${data.more ? '可继续翻页' : '已到末页'} · 追踪号 ${data.trace}`
}
import { useUserStore } from '@/stores/user'
import { api } from '@/api/client'

const storageKey = 's1-bridge'
let key = sessionStorage.getItem(storageKey)
const pending = ref(false)
const verify = ref(false)
const status = ref('')
const app = createApp({render: () => h(RouterView)})
app.use(createPinia()).use(ElementPlus)
const store = useUserStore()
async function call(op, data, request = {}) {
  const response = await fetch('/bridge', {method:'POST', credentials:'omit', redirect:'error',
    headers:{'Content-Type':'application/json'}, body:JSON.stringify({key,op,data,...request})})
  if (!response.ok) throw Error('S1 request refused')
  return response.status === 204 ? null : response.json()
}

api.defaults.adapter = async config => {
  const {method,url} = config
  if (config.headers.has('Authorization') || config.headers.has('X-App-Switch-Session')) throw Error('Unexpected session')
  let data
  if (method === 'get' && url === '/menus') data = [
    {id:1,code:'people.app',label:'合成花名册',parent_id:null},
    {id:2,code:'data.view',label:'数据查看',parent_id:null},
  ]
  else if (method === 'get' && url === '/performance/identity-switch/capability') data={generation:0,others_enabled:false}
  else if (method === 'get' && !url.startsWith('/roles') && !url.startsWith('/me/mcp/')) data=[]
  else data = await call('api',config.data ? JSON.parse(config.data) : undefined,{method,path:url})
  return {data,status:method==='delete'?204:200,statusText:'OK',headers:{},config}
}

const callback = location.pathname === '/callback'
const query = new URLSearchParams(location.search)
if (callback) history.replaceState(null,'','/')
try {
  if (key) store.user = await call('session')
} catch {
  sessionStorage.removeItem(storageKey)
  key = null
}
const admin = store.user?.id === 3
store.roles = [admin ? '合成管理' : '合成成员']
store.menus = admin ? [{id:3,code:'system.roles',label:'角色配置',parent_id:null,can_update:true,can_create:false}] : []
async function run(action) {
  if (pending.value) return
  pending.value = true
  status.value = ''
  try { await action() }
  catch { status.value = '操作未通过。请核对角色接入资格、当前会话和本人授权状态。' }
  finally { pending.value = false }
}
function button(label, action, primary = false) {
  return h(UiButton,{disabled:pending.value,variant:primary?'primary':'secondary',onClick:()=>run(action)},()=>label)
}
function login(name) {
  return async () => {
    const session = await call('login',name)
    sessionStorage.setItem(storageKey,session.key)
    location.replace(name === '合成管理' ? '/roles' : '/')
  }
}
const stage = ref(0)
async function scenario() {
  page.value = null
  const data = await call('scenario')
  page.value = data.rows ? data : null
  status.value = data.result + (data.trace ? ' · 追踪号 '+data.trace : '')
  stage.value++
}
function leave() {
  sessionStorage.removeItem(storageKey)
  location.replace('/')
}
const panel = {render() {
  const user = store.user
  const control = !user ? [h('p','选择本次合成身份。无需输入任何账号或密码。'),
    button('合成管理',login('合成管理')),button('甲',login('甲'),true),button('乙',login('乙'))] : [
    h('p',`当前身份：${user.display_name} · ${admin ? '仅修改 S1-甲、S1-乙 的 MCP 接入，其他项目请保持原样。' : '从右上角账号菜单打开「个人设置」，可查看服务地址、最近使用或撤销授权。'}`),
    admin && user.us2 && button('准备固定场景：甲乙接入、甲限时 E 和停用演练',scenario),
    admin && user.s1 && button('关闭隔离实例',async()=>{status.value=(await call('finish')).result}),
    !admin && !verify.value && (!user.us2 || !connected.value) && button('发起连接',async()=>{await call('start');verify.value = true},true),
    !admin && verify.value && button('模拟飞书确认：'+user.display_name,async()=>{
      const {ref} = await call('verify')
      verify.value = false
      await router.replace({path:'/',query:{mcp_request:ref}})
    },true),
    user.us2 && connected.value && (user.endpoint === 'A2' ? stage.value < 4 && button([
      'A2 重读与普通上限','A2 批量与总上限','撤销 A1 后验证切窗','验证停止与恢复'][stage.value],scenario,true)
      : !stage.value && button(user.endpoint+' 首次查询',scenario,true)),
    !admin && user.s1 && !user.us2 && connected.value && (!page.value || page.value.more) && button(page.value ? '下一页' : '查询 2026 年入职人员',readPage,true),
    !admin && button('检查原凭据',async()=>{status.value=(await call('check')).result}),
    button('返回身份选择',leave)]
  return h(UiSurface,{},()=>h('section',{style:{padding:'var(--spacing-6)',display:'flex',gap:'var(--spacing-3)',flexWrap:'wrap',alignItems:'center'}},[
    h('h2',{style:{width:'100%',fontSize:'var(--font-size-lg)'}},user?.us2 ? 'S1 合成验收 · 双端累计与停止' : user?.s1 ? 'S1 合成验收 · 普通查询' : user ? 'S1 合成验收 · 明细关闭' : 'S1 合成验收'),...control,
    h('p',{role:'status',style:{width:'100%'}},pending.value?'正在核对，请稍候…':status.value),
    page.value && h(UiTable,{columns,rows:page.value.rows,rowKey:'employee_ref','aria-label':'2026 年入职人员'})]))
}}
const router=createRouter({history:createWebHistory(),routes:key ? [{path:'/',component:Layout,children:[
  {path:'',component:panel}, {path:'roles',component:admin?{render:()=>[h(panel),h(Roles)]}:panel}]}] : [{path:'/:pathMatch(.*)*',component:panel}]})
app.use(router)
await router.isReady()
app.mount('#app')
if (callback && key) await run(async()=>{
  if (query.size!==2) throw Error('invalid callback')
  status.value=(await call('callback',Object.fromEntries(query))).result
  connected.value = query.has('code')
})
