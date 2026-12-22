import {useEffect,useRef,useState} from 'react'
import {ArrowLeft,Check,ChevronDown,Copy,Link2,LockKeyhole,RefreshCw,Send,UserPlus,Users} from 'lucide-react'
import {Comparison,displayName,type Pair,type Scores} from './FriendComparison'
import './friends.css'
import {useLaunchReady} from './launch'
import { fetchAgain } from './net'

type Pending=Pair&{expires:number}
type Summary=Scores&{
  alias:string|null,invite:{ref:string,expires:number}|null,code?:string,direct:boolean,
  preview?:{alias:string,expires:number},incoming:Pending[],outgoing:Pending[]
}
type Command=
  | {action:'alias',alias:string}|{action:'issue',alias?:string}|{action:'disable'}
  | {action:'preview',code:string}
  | {action:'request',code:string,owner:string,consent:true,history:boolean,alias?:string}
  | {action:'approve',ref:string,consent:true,history:boolean}
  | {action:'history',ref:string,consent:boolean}
  | {action:'remove'|'revoke',ref:string}
type SendCommand=(body:Command)=>void
type Props={initData:string,close:()=>void,invite:string,botName:string,share:(url:string)=>void}

function deadline(seconds:number){
  return new Date(seconds*1000).toLocaleString('ru',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})
}
function suggestion(){
  const names=['Лис','Панда','Сокол','Север','Искра','Рысь','Туман','Кедр','Ветер','Комета']
  const dice=crypto.getRandomValues(new Uint16Array(2))
  return names[dice[0]%names.length]+' '+(100+dice[1]%900)
}
function parseCode(raw:string,bot:string){
  const text=raw.trim()
  if(/^https:\/\//i.test(text)){
    try{
      const url=new URL(text)
      if(url.host.toLowerCase()!=='t.me'||url.pathname.toLowerCase()!=='/'+bot.toLowerCase())return ''
      const param=url.searchParams.get('startapp')??url.searchParams.get('start')
      return param?.match(/^friend_([2-9A-HJ-NP-Z]{16})$/i)?.[1]||''
    }catch{return ''}
  }
  return text.replace(/[-\s]/g,'').toUpperCase()
}

function Scope({value,set}:{value:boolean,set:(on:boolean)=>void}){
  return <div className="fr-scope">
    <strong>Сравнивать результаты</strong>
    <div className="fr-tabs" role="group" aria-label="Какие периоды открыть">
      <button type="button" aria-pressed={!value} onClick={()=>set(false)}>Только 7 дней</button>
      <button type="button" aria-pressed={value} onClick={()=>set(true)}>Все периоды</button>
    </div>
    <p>{value?'За 7, 30, 90 дней и всё время, если вы оба согласны.':'Только за последние 7 дней. Можно изменить позже.'}</p>
  </div>
}
function PendingCard({item,incoming,busy,send}:{item:Pending,incoming:boolean,busy:boolean,send:SendCommand}){
  const [full,choose]=useState(item.theirs)
  return <section className="surface fr-pending">
    <small>{incoming?'Запрос в друзья':'Ждём подтверждения'} · до {deadline(item.expires)}</small>
    <h2><Users size={22}/>{item.alias}</h2>
    {incoming?<><p>Принимай запрос, только если узнаёшь друга. Вы увидите дни занятий, число ответов на карточки, слов по памяти, текстов и заданий.</p>
      {item.theirs?<Scope value={full} set={choose}/>:<p>Друг выбрал сравнение за последние 7 дней.</p>}
    </>:<p>Запрос отправлен. Пока друг его не примет, результаты закрыты.</p>}
    <p className="fr-check">Для сверки в чате · <b>{item.ref.slice(0,6).toUpperCase()}</b></p>
    {incoming&&<button className="primary" disabled={busy}
      onClick={()=>send({action:'approve',ref:item.ref,consent:true,history:full})}><Check size={20}/>Добавить в друзья</button>}
    <button className="link fr-center" disabled={busy} onClick={()=>send({action:'remove',ref:item.ref})}>
      {incoming?'Отклонить':'Отменить запрос'}
    </button>
  </section>
}

export function Friends({initData,close,invite,botName,share}:Props){
  const canShare=/^[a-z0-9_]+bot$/i.test(botName)
  const [data,update]=useState<Summary>()
  const [busy,setBusy]=useState(false)
  const [error,fail]=useState('')
  useLaunchReady(Boolean(data || error))
  const [alias,name]=useState(suggestion)
  const [raw,enter]=useState(invite)
  const [join,tab]=useState(!!invite)
  const [full,choose]=useState(true)
  const [copied,copyState]=useState('')
  const [confirm,ask]=useState('')
  const [notice,tell]=useState('')
  const lock=useRef<{quiet:boolean,controller:AbortController}|null>(null)
  const output=useRef<HTMLInputElement>(null)
  const code=parseCode(raw,botName)
  const link=(value:string,direct=data?.direct)=>'https://t.me/'+botName+(direct?'?startapp=':'?start=')+'friend_'+value.replaceAll('-','')
  function sendLink(value:string,direct=data?.direct){
    const text=direct?'Давай учить английский вместе! Открой приглашение и отправь мне запрос в друзья. Ссылка действует 24 часа.':
      'Давай учить английский вместе! Нажми «Запустить» в чате с ботом, затем «Открыть приглашение». Ссылка действует 24 часа.'
    try{share('https://t.me/share/url?url='+encodeURIComponent(link(value,direct))+'&text='+encodeURIComponent(text))}
    catch{tell('Скопируй ссылку и отправь другу в личный чат.')}
  }
  async function request(body?:Command,quiet=false,send=false){
    // A background refresh should never swallow the user's next tap.
    if(lock.current&&(!lock.current.quiet||quiet))return
    lock.current?.controller.abort()
    const controller=new AbortController()
    lock.current={quiet,controller}
    const timer=window.setTimeout(()=>controller.abort(),16000)
    if(!quiet){setBusy(true);fail('');tell('')}
    try{
      const response=await fetchAgain('/api/friends',{
        headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'},
        method:body?'POST':'GET',body:body?JSON.stringify(body):undefined,
        signal:controller.signal
      })
      const result=await response.json()
      if(lock.current?.controller!==controller)return
      if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:'Не удалось обновить список.')
      update(prev=>({...result,
        preview:result.preview||(!body&&prev?.preview&&prev.preview.expires>Date.now()/1000?prev.preview:undefined),
        code:result.code||(result.invite&&prev?.invite?.ref===result.invite.ref?prev?.code:undefined)}))
      if(send&&body?.action==='issue'&&result.code)sendLink(result.code,result.direct)
      if(!quiet&&result.alias)name(result.alias)
      if(body?.action==='request'||body?.action==='disable'){enter('');tab(false)}
      if(body?.action==='issue'||!result.invite)copyState('')
      if(quiet)return
      ask('')
      if(body?.action==='disable'){name(suggestion());tell('Обмен отключён. Учебный прогресс сохранён.')}
      if(body?.action==='remove')tell('Обмен закрыт для обоих.')
      if(body?.action==='approve')tell('Друг добавлен. Теперь можно сравнивать результаты.')
      if(body?.action==='revoke')tell('Приглашение отменено.')
      if(body?.action==='alias')tell('Псевдоним изменён.')
      if(body?.action==='history')tell(body.consent?'Согласие на все периоды сохранено.':'Для этой пары доступна только неделя.')
      if(body&&body.action!=='issue')window.scrollTo(0,0)
    }catch(err){
      if(quiet||lock.current?.controller!==controller)return
      fail(err instanceof Error&&err.name==='Error'?err.message:'Нет связи. Обнови список, чтобы проверить изменения.')
      if(body?.action==='preview'||body?.action==='request')update(prev=>prev?{...prev,preview:undefined}:prev)
      window.scrollTo(0,0)
    }finally{
      window.clearTimeout(timer)
      if(lock.current?.controller===controller){lock.current=null;setBusy(false)}
    }
  }
  const waiting=Boolean(data?.invite||data?.outgoing.length||data?.friends.some(f=>f.mine&&!f.theirs))
  useEffect(()=>{
    void request(invite?{action:'preview',code:invite}:undefined)
    return ()=>{lock.current?.controller.abort();lock.current=null}
  },[])
  useEffect(()=>{
    const resume=()=>{if(!document.hidden)void request(undefined,true)}
    document.addEventListener('visibilitychange',resume)
    const timer=waiting?window.setInterval(resume,12000):undefined
    return ()=>{document.removeEventListener('visibilitychange',resume);window.clearInterval(timer)}
  },[waiting])

  const value=data?.code?(canShare?link(data.code):data.code):''
  async function copy(){
    try{await navigator.clipboard.writeText(value);copyState('Скопировано')}
    catch{output.current?.focus();output.current?.select();copyState('Скопируй выделенный текст')}
  }
  function switchForm(next:boolean){
    tab(next);enter('');fail('');tell('')
    if(data?.preview)update({...data,preview:undefined})
    window.scrollTo(0,0)
  }
  const aliasField=<label className="fr-alias">Твой псевдоним
    <input value={alias} onChange={e=>name(e.target.value)} placeholder="Например, Север"
      autoComplete="off" minLength={2} maxLength={24} required/>
  </label>
  const nickname=data?.alias?<p>Твой псевдоним · <b>{data.alias}</b></p>:<>
    {aliasField}<p>Можно оставить предложенный или написать свой.</p>
  </>
  const valid=!!data?.alias||alias.trim().length>=2
  const optionalAlias=data?.alias?{}:{alias:alias.trim()}
  const noPeers=!data?.friends.length
  const pending=Boolean(data?.outgoing.length||data?.incoming.length)
  const send:SendCommand=body=>void request(body)
  const manage=(ref:string,consent:boolean)=>send({action:'history',ref,consent})
  const comparison=data&&<Comparison data={data} busy={busy} allow={manage}/>
  const privacy=<div className="fr-private"><LockKeyhole size={17}/><p>Друг видит псевдоним и пять итогов. Имя из Telegram, карточки, ошибки и календарь остаются личными.</p></div>
  const form=data&&<section className="surface fr-add">
    {join?<>{data.preview?<div className="fr-accept">
      <div className="fr-welcome"><span><UserPlus size={26}/></span><div>
        <small>Тебя приглашает</small><h2>{data.preview.alias}</h2>
      </div></div>
      {nickname}
      <Scope value={full} set={choose}/>
      <p>После подтверждения вы увидите дни занятий, число ответов на карточки, слов по памяти, текстов и заданий.</p>
      <button type="button" className="primary" disabled={busy||!valid}
        onClick={()=>send({action:'request',code,owner:data.preview!.alias,consent:true,history:full,...optionalAlias})}>
        <Send size={18}/>Отправить запрос</button>
      <button className="link fr-center" type="button" onClick={()=>invite?close():switchForm(false)}>Не сейчас</button>
    </div>:<form onSubmit={e=>{e.preventDefault();if(code)send({action:'preview',code})}}>
      <h2>Войти по приглашению</h2>
      <label htmlFor="friend-code">Ссылка или код друга</label>
      <input id="friend-code" autoComplete="off" autoCapitalize="off" spellCheck={false}
        value={raw} disabled={busy} onChange={e=>enter(e.target.value)} maxLength={160} placeholder="Вставь ссылку или код"/>
      {raw&&!code&&<p>Нужна ссылка-приглашение этого бота.</p>}
      <button className="primary" disabled={busy||!code}>Проверить приглашение</button>
      <button type="button" className="link fr-center" onClick={()=>switchForm(false)}>Назад к друзьям</button>
    </form>}</>:<>
      <div className="fr-welcome"><span><UserPlus size={24}/></span><div>
        <h2>{data.invite?'Приглашение готово':noPeers?'Занимайтесь вместе':'Добавить друга'}</h2>
        <small>{data.invite?'Действует до '+deadline(data.invite.expires):'Одна ссылка · один друг · 24 часа'}</small>
      </div></div>
      {!data.invite?<>{nickname}
        <p>Отправь ссылку в личный чат. Когда друг откликнется, подтверди его запрос.</p>
        <button className="primary" disabled={busy||!valid}
          onClick={()=>request({action:'issue',...optionalAlias},false,canShare)}>
          {canShare?<><Send size={19}/>Пригласить в Telegram</>:'Создать код'}</button>
      </>:<>
        {data.code?<>{canShare&&<button className="primary" disabled={busy}
          onClick={()=>sendLink(data.code!)}><Send size={18}/>Поделиться в Telegram</button>}
          <div className="fr-copy"><input ref={output} aria-label="Приглашение" value={value} readOnly onFocus={e=>e.target.select()}/>
            <button className="link" onClick={copy}>{copied?<Check size={17}/>:<Copy size={17}/>}{copied||(canShare?'Копировать ссылку':'Копировать код')}</button>
          </div>
          {canShare&&<p>Код для ввода вручную · <b>{data.code}</b></p>}
        </>:<p>Ссылка уже создана. Чтобы выпустить новую, сначала отмени действующую.</p>}
        <p>Запрос появится здесь. Если бот может писать тебе в Telegram, он также пришлёт уведомление.</p>
        <button className="link fr-center" disabled={busy} onClick={()=>send({action:'revoke',ref:data.invite!.ref})}>Отменить приглашение</button>
      </>}
      <button className="link fr-center" onClick={()=>switchForm(true)}><Link2 size={17}/>У меня есть ссылка или код</button>
    </>}
  </section>
  return <div className="friends">
    <header>
      <button aria-label="Назад" className="icon" onClick={close}><ArrowLeft/></button>
      <div className="title"><h1>Друзья</h1><small>{data?.alias?'Твой псевдоним · '+data.alias:'Сравнение прогресса'}</small></div>
      <button aria-label="Обновить список друзей" className="icon" disabled={busy}
        onClick={()=>request(join&&code?{action:'preview',code}:undefined)}><RefreshCw/></button>
    </header>
    {error&&<div className="message" role="alert">{error}
      <button disabled={busy} onClick={()=>{if(!data)switchForm(false);void request()}}>{!data&&join?'К друзьям':'Обновить'}</button>
    </div>}
    {notice&&<div className="message" role="status">{notice}</div>}
    {!data&&busy&&<p role="status">Открываем раздел…</p>}
    {data&&<>
      {join&&form}
      {!join&&<>
        {data.incoming.map(item=><PendingCard key={item.ref} incoming item={item} busy={busy} send={send}/>)}
        {data.outgoing.map(item=><PendingCard key={item.ref} incoming={false} item={item} busy={busy} send={send}/>)}
        {!noPeers&&comparison}
        {(noPeers&&!pending)||data.invite?form:
          <details className="surface fr-invite-fold">
            <summary><UserPlus size={19}/>Пригласить друга<ChevronDown size={16}/></summary>{form}
          </details>}
      </>}
      {privacy}
      {!join&&noPeers&&comparison}
      {!join&&data.alias&&<section className="surface fr-manage">
        <h2>Управление доступом</h2>
        {data.friends.map(friend=><div className="fr-friend" key={friend.ref}>
          <div className="line"><b>{displayName(friend,data.friends)}</b>
            <button className="link" disabled={busy} onClick={()=>ask(friend.ref)}>Удалить</button>
          </div>
          {confirm===friend.ref?<div>
            <p>Сравнение с {displayName(friend,data.friends)} исчезнет у вас обоих.</p>
            <div className="line"><button onClick={()=>ask('')}>Оставить</button>
              <button className="fr-danger" disabled={busy} onClick={()=>send({action:'remove',ref:friend.ref})}>Прекратить обмен</button></div>
          </div>:<>
            <p>{friend.periods?'Вы сравниваете результаты за все периоды.':friend.mine?'Ждём согласия друга на все периоды.':
              'Доступны только итоги за последние 7 дней.'}</p>
            <button className="link" disabled={busy} onClick={()=>manage(friend.ref,!friend.mine)}>
              {friend.mine?'Оставить только 7 дней':'Разрешить все периоды'}</button>
          </>}
        </div>)}
        <details>
          <summary>Изменить псевдоним <ChevronDown size={16}/></summary>
          {data.invite||pending?<p>Сначала заверши или отмени приглашения и запросы.</p>:
            <form onSubmit={event=>{event.preventDefault();send({action:'alias',alias:alias.trim()})}}>{aliasField}
              <button className="primary" disabled={busy||alias.trim().length<2||alias.trim()===data.alias}>Сохранить псевдоним</button>
            </form>}
        </details>
        {confirm!=='disable'?<button className="fr-danger" onClick={()=>ask('disable')}>Отключить обмен</button>:<>
          <p>Удалить псевдоним, код и все связи? Твой учебный прогресс сохранится.</p>
          <div className="line"><button onClick={()=>ask('')}>Назад</button>
            <button className="fr-danger" disabled={busy} onClick={()=>send({action:'disable'})}>Да, отключить</button></div>
        </>}
      </section>}
    </>}
  </div>
}
