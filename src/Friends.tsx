import {useEffect, useRef, useState} from 'react'
import {ArrowLeft, Check, ChevronDown, Copy, LockKeyhole, RefreshCw, UserPlus, Users} from 'lucide-react'
import './friends.css'

type Week = {days:number, cards:number, reading:number, tasks:number} | null
type Pending = {ref:string, alias:string, expires:number}
type Friend = {ref:string, alias:string, week:Week}
type Summary = {
  alias:string|null, day:string, self:Week, friends:Friend[],
  invite:{ref:string, expires:number}|null, code?:string,
  preview?:{alias:string, expires:number}, incoming:Pending[], outgoing:Pending[]
}
type Command =
  | {action:'alias', alias:string} | {action:'issue'|'disable'}
  | {action:'preview', code:string} | {action:'request', code:string, owner:string, consent:true}
  | {action:'approve', ref:string, consent:true} | {action:'remove'|'revoke', ref:string}

function deadline(seconds:number){
  return new Date(seconds*1000).toLocaleString('ru',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})
}
function range(day:string){
  const end=new Date(day+'T12:00')
  const start=new Date(end)
  start.setDate(start.getDate()-6)
  const format=(date:Date)=>date.toLocaleDateString('ru',{day:'numeric',month:'short'})
  return format(start)+' – '+format(end)
}

function Totals({alias,week}:{alias:string,week:Week}){
  return <tr><th scope="row">{alias}</th>
    {week?<><td>{week.days}</td><td>{week.cards}</td><td>{week.reading}</td><td>{week.tasks}</td></>:
      <td colSpan={4}>Пока нет данных</td>}
  </tr>
}

function Comparison({data}:{data:Summary}){
  return <section className="surface fr-week">
    <h2><Users size={21}/>Последние 7 дней</h2>
    <table>
      <thead><tr><th scope="col">Кто</th><th scope="col">Дни</th><th scope="col">Карты</th>
        <th scope="col">Тексты</th><th scope="col">Задачи</th></tr></thead>
      <tbody>
        <Totals alias="Ты" week={data.self}/>
        {data.friends.map(friend=><Totals key={friend.ref} {...friend}/>)}
      </tbody>
    </table>
    <p>Считаем дни с занятиями, ответы на карточки, прочитанные тексты и задания по словам, грамматике и диалогам. Новый день начинается в 04:00 по времени сервера.</p>
  </section>
}

function Connections({items,incoming,busy,send}:{
  items:Pending[], incoming:boolean, busy:boolean, send:(body:Command)=>void
}){
  return <>{items.map(item=><section key={item.ref} className="surface fr-pending">
    <small>{incoming?'Запрос от друга':'Ждём подтверждения'} · до {deadline(item.expires)}</small>
    <h2>{item.alias}</h2>
    <p>{incoming?'Сверь эти знаки с другом перед подтверждением.':'Передай другу эти знаки, чтобы он узнал твой запрос.'}
      {' '}<strong>{item.ref.slice(0,6).toUpperCase()}</strong></p>
    <p>{incoming?'После подтверждения вы оба увидите недельные итоги друг друга.':
      'Пока друг не подтвердил запрос, вы видите только псевдонимы.'}</p>
    {incoming&&<button className="primary" disabled={busy} onClick={()=>send({action:'approve',ref:item.ref,consent:true})}>
      Подтвердить обмен
    </button>}
    <button className="link fr-center" disabled={busy} onClick={()=>send({action:'remove',ref:item.ref})}>
      {incoming?'Отклонить':'Отменить запрос'}
    </button>
  </section>)}</>
}

export function Friends({initData,close,invite,botName,share}:{
  initData:string,close:()=>void,invite:string,botName:string,share:(url:string)=>void
}){
  const canShare=/^[a-z0-9_]+bot$/i.test(botName)
  const [data,update]=useState<Summary>()
  const [busy,setBusy]=useState(false)
  const [error,fail]=useState('')
  const [alias,name]=useState('')
  const [code,enter]=useState(invite)
  const [join,tab]=useState(!!invite)
  const [copied,copyState]=useState('')
  const [confirm,ask]=useState('')
  const [notice,tell]=useState('')
  const lock=useRef(false)
  const output=useRef<HTMLInputElement>(null)

  function sendLink(value:string){
    const url='https://t.me/'+botName+'?start=friend_'+value.replaceAll('-','')
    const text='Давай учить английский вместе! Открой приглашение в «Репетиторе» и отправь мне запрос.'
    try{share('https://t.me/share/url?'+new URLSearchParams({url,text}).toString())}
    catch{tell('Не удалось открыть Telegram. Скопируй одноразовый код и передай другу.')}
  }
  async function request(body?:Command,quiet=false,send=false){
    if(lock.current)return
    lock.current=true
    setBusy(true)
    fail('')
    tell('')
    try{
      const response=await fetch('/api/friends',{
        headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'},
        method:body?'POST':'GET',body:body?JSON.stringify(body):undefined,
        signal:AbortSignal.timeout(16000)
      })
      const result=await response.json()
      if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:'Не удалось обновить список.')
      update(prev=>({...result,
        preview:result.preview||(!body&&prev?.preview&&prev.preview.expires>Date.now()/1000?prev.preview:undefined),
        code:result.code||(result.invite&&prev?.invite?.ref===result.invite.ref?prev?.code:undefined)}))
      if(send&&body?.action==='issue'&&result.code)sendLink(result.code)
      if(!quiet||body)name(result.alias||'')
      if(body?.action==='request'||body?.action==='disable'){enter('');tab(false)}
      if(body?.action==='issue'||!result.invite)copyState('')
      ask('')
      if(body?.action==='disable')tell('Все связи и приглашения удалены. Результаты видишь только ты.')
      if(body?.action==='remove')tell('Обмен закрыт для обоих.')
      if(body?.action==='approve')tell('Теперь вы можете сравнивать результаты.')
      if(body?.action==='revoke')tell('Код больше не действует.')
      if(!quiet&&body?.action!=='preview'&&body?.action!=='issue')window.scrollTo(0,0)
    }catch(err){
      fail(err instanceof Error&&err.name==='Error'?err.message:'Нет связи. Обнови список, чтобы проверить изменения.')
      window.scrollTo(0,0)
    }finally{lock.current=false;setBusy(false)}
  }
  const checked=useRef(false)
  useEffect(()=>{
    if(!checked.current&&invite&&code===invite&&data?.alias&&join&&!busy){
      checked.current=true
      void request({action:'preview',code})
    }
  },[data?.alias,busy,join])
  useEffect(()=>{
    void request()
    function resume(){if(!document.hidden)void request(undefined,true)}
    document.addEventListener('visibilitychange',resume)
    return ()=>document.removeEventListener('visibilitychange',resume)
  },[])

  async function copy(){
    if(!data?.code)return
    try{
      await navigator.clipboard.writeText(data.code)
      copyState('Скопировано')
    }catch{
      output.current?.focus()
      output.current?.select()
      copyState('Скопируй выделенный код')
    }
  }
  function changeCode(value:string){
    enter(value)
    if(data?.preview)update({...data,preview:undefined})
  }
  const aliasForm=<form onSubmit={e=>{e.preventDefault();void request({action:'alias',alias:alias.trim()})}}>
    <label htmlFor="friend-alias">Твой псевдоним</label>
    <input id="friend-alias" value={alias} onChange={e=>name(e.target.value)} placeholder="Например, Север"
      autoComplete="off" minLength={2} maxLength={24} required/>
    <p>От 2 до 24 символов. Не указывай личные данные.</p>
    <button className="primary" disabled={busy||alias.trim().length<2||alias.trim()===data?.alias}>
      {data?.alias?'Сохранить псевдоним':'Продолжить'}
    </button>
  </form>
  return <div className="friends">
    <header>
      <button aria-label="Назад" className="icon" onClick={close}><ArrowLeft/></button>
      <div className="title"><h1>Друзья</h1><small>{data?range(data.day):'Результаты за неделю'}</small></div>
      <button aria-label="Обновить список друзей" className="icon" disabled={busy} onClick={()=>request()}><RefreshCw/></button>
    </header>
    {error&&<div className="message" role="alert">{error}<button disabled={busy} onClick={()=>request()}>Обновить</button></div>}
    {notice&&<div className="message" role="status">{notice}</div>}
    {!data&&busy&&<p role="status">Загружаем результаты…</p>}
    {data&&<>
      <div className="fr-private"><LockKeyhole size={18}/>
        <p>{data.friends.length?'Сравнение доступно только подтверждённым друзьям.':'Результаты видишь только ты.'}
          {' '}Друг увидит твой псевдоним и четыре итога за неделю. Имя из Telegram, ответы и ошибки останутся скрыты.</p>
      </div>
      {!data.alias&&<section className="surface">
        <h2>Занимайтесь вместе</h2>
        <p>{invite?'Тебя пригласили в друзья. Выбери псевдоним, чтобы увидеть приглашение.':
          'Выбери псевдоним, затем пригласи друга через Telegram.'} Обмен начнётся после подтверждения с обеих сторон.</p>
        {aliasForm}
      </section>}
      <Connections items={data.incoming} incoming busy={busy} send={request}/>
      <Connections items={data.outgoing} incoming={false} busy={busy} send={request}/>
      {data.alias&&<>
        <section className="surface">
          <h2><UserPlus size={21}/>{join&&code&&code===invite?'Приглашение в друзья':'Добавить друга'}</h2>
          <p>Твой псевдоним — <b>{data.alias}</b></p>
          <div className="fr-tabs" role="group" aria-label="Как подключиться">
            <button aria-pressed={!join} onClick={()=>tab(false)}>Пригласить</button>
            <button aria-pressed={join} onClick={()=>tab(true)}>{invite&&code===invite?'Приглашение':'Ввести код'}</button>
          </div>
          {!join&&!data.invite&&<>
            <p>Приглашение действует сутки для одного запроса. Отправь его в личный чат. Получатель увидит твой псевдоним.</p>
            {canShare&&<button className="primary" disabled={busy}
              onClick={()=>request({action:'issue'},false,true)}>Пригласить друга в Telegram</button>}
            <button className={canShare?'link fr-center':'primary'} disabled={busy} onClick={()=>request({action:'issue'})}>Создать код</button>
          </>}
          {!join&&data.invite&&<>
            {data.code?<>{canShare&&<button className="primary" disabled={busy}
              onClick={()=>sendLink(data.code!)}>Поделиться в Telegram</button>}<div className="fr-code">
              <input ref={output} aria-label="Твой одноразовый код" value={data.code} onFocus={e=>e.target.select()} readOnly/>
              <button className="link" onClick={copy}>{copied?<Check size={18}/>:<Copy size={18}/>}{copied||'Скопировать код'}</button>
            </div></>:<p>Приглашение уже создано. Для новой ссылки отмени действующее приглашение.</p>}
            <p>Действует до {deadline(data.invite.expires)}. Когда друг отправит запрос, обнови этот экран и подтверди обмен.</p>
            <button className="link fr-center" disabled={busy} onClick={()=>request({action:'revoke',ref:data.invite!.ref})}>Отменить код</button>
          </>}
          {join&&code===invite&&invite&&data.preview?<div>
            <h2>{data.preview.alias}</h2>
            <p>Ссылка действует до {deadline(data.preview.expires)}. Отправь запрос, если узнаёшь друга. После его подтверждения вы увидите итоги друг друга за неделю.</p>
            <button type="button" className="primary" disabled={busy}
              onClick={()=>request({action:'request',code,owner:data.preview!.alias,consent:true})}>Принять и отправить запрос</button>
            <button className="link fr-center" disabled={busy} onClick={close}>Не сейчас</button>
          </div>:join&&<form onSubmit={e=>{e.preventDefault();if(!data.preview)void request({action:'preview',code})}}>
            <label htmlFor="friend-code">Одноразовый код друга</label>
            <input id="friend-code" autoComplete="off" autoCapitalize="characters" spellCheck={false}
              value={code} disabled={busy} onChange={e=>changeCode(e.target.value)} maxLength={32} placeholder="XXXX-XXXX-XXXX-XXXX"/>
            {!data.preview?<button className="primary" disabled={busy||!code.trim()}>Проверить код</button>:<>
              <p>Код от <b>{data.preview.alias}</b>. После отправки запроса друг увидит твой псевдоним. Если он подтвердит, вы оба увидите итоги друг друга за неделю.</p>
              <button type="button" className="primary" disabled={busy}
                onClick={()=>request({action:'request',code,owner:data.preview!.alias,consent:true})}>Запросить обмен</button>
            </>}
          </form>}
        </section>
      </>}
      <Comparison data={data}/>
      {data.alias&&<>
        <section className="surface fr-manage">
          <h2>Управление доступом</h2>
          {data.friends.map(friend=><div className="fr-friend" key={friend.ref}>
            <div className="line"><b>{friend.alias}</b>
              <button className="link" disabled={busy} onClick={()=>ask(friend.ref)}>Удалить</button>
            </div>
            {confirm===friend.ref&&<div>
              <p>Сравнение с {friend.alias} исчезнет у вас обоих.</p>
              <div className="line"><button onClick={()=>ask('')}>Оставить</button>
                <button className="fr-danger" disabled={busy} onClick={()=>request({action:'remove',ref:friend.ref})}>Прекратить обмен</button></div>
            </div>}
          </div>)}
          <details>
            <summary>Изменить псевдоним <ChevronDown size={16}/></summary>
            {data.invite||data.incoming.length+data.outgoing.length>0?
              <p>Сначала заверши или отмени приглашения и запросы.</p>:aliasForm}
          </details>
          {confirm!=='disable'?<button className="fr-danger" onClick={()=>ask('disable')}>Отключить обмен</button>:<>
            <p>Удалить псевдоним, код и все связи? Твой учебный прогресс сохранится.</p>
            <div className="line"><button onClick={()=>ask('')}>Назад</button>
              <button className="fr-danger" disabled={busy} onClick={()=>request({action:'disable'})}>Да, отключить</button></div>
          </>}
        </section>
      </>}
    </>}
  </div>
}
