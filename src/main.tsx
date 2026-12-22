/// <reference types="vite/client" />
import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ArrowLeft, BookOpen, ChartNoAxesColumn, ChevronDown, ChevronsUp, CircleCheck, Layers, MessageCircle, Plus, RotateCcw, Settings2, X } from 'lucide-react'
import './style.css'
import { Bookmark, ChevronRight, LibraryBig, PanelsTopLeft, Search } from 'lucide-react'
import { cardCount, Drawing, Library } from './Library'
import { Grammar } from './Grammar'
import {GrammarCourse} from './GrammarCourse'
import { CourseDiary } from './CourseDiary'
import { Drills } from './Drills'
import { Dialogues } from './Dialogues'
import { Reading } from './Reading'
import { Friends } from './Friends'
import { Today, type Overview, type Course, type Intent, type HubPanel } from './Today'
import { Pace, type PaceInfo } from './Pace'
import { useLaunchReady } from './launch'
import { StartLevel, type Level } from './StartLevel'
import { Guide } from './Guide'
import { AutoplayChoice, setAutoplay, Speak, SpeakPair, useAutoSpeech } from './Speak'
import { fetchAgain } from './net'

type Telegram = {
  initData: string
  ready(): void
  expand(): void
  openTelegramLink?(url: string): void
  HapticFeedback?: { selectionChanged(): void }
}
const tg = (window as Window & {Telegram?: {WebApp?: Telegram}}).Telegram?.WebApp
const botName = (import.meta.env.VITE_BOT_USERNAME ?? '').replace(/^@/, '')
const fragment = new URLSearchParams(location.hash.slice(1))
const query = new URLSearchParams(location.search)
// Both formats are navigation hints only. The server verifies the Telegram
// signature and previews the invitation without consuming it or accepting it.
const startParam = new URLSearchParams(tg?.initData || '').get('start_param') ?? query.get('tgWebAppStartParam')
const friendCode = startParam?.match(/^friend_([2-9A-HJ-NP-Z]{16})$/)?.[1] || fragment.get('friend') || ''
const invitation = /^[2-9A-HJ-NP-Z]{16}$/.test(friendCode) ? friendCode : ''
const openFriends = Boolean(invitation || fragment.get('friends')==='1')
if (openFriends) {
  const label = document.getElementById('launch-label')
  if (label) label.textContent = invitation ? 'Открываем приглашение…' : 'Загружаем список друзей…'
  query.delete('tgWebAppStartParam')
  const rest=query.toString()
  history.replaceState(null, '', location.pathname + (rest?'?'+rest:''))
}
// Fall back to signalling readiness here if the small bootstrap failed to load.
if (!document.getElementById('launch-screen')?.hasAttribute('data-ready')) {
  tg?.ready()
  tg?.expand()
}

export type Snapshot = {
  active: string
  needs_choice: boolean
  start: Level|null
  version: string
  deck: string
  daily: number
  extra_options: number[]
  extra_today: boolean
  pace: PaceInfo
  counts: number[]
  total: number
  main_count: number
  headings: number
  leveled: number
  seen: number
  known_count: number
  known_undo: {id:number,word:string}|null
  week: {date: string, reviews: number}[]
  sound: boolean
  autoplay: boolean
  card: {word:string,audio:string|null,wordAudio:string|null,id:number,review:boolean,dialog:boolean,icon?:string,mine?:string[],front: string, back: string, intervals: string[]} | null
  undo: boolean
}
type Panel = Course | 'add' | 'choice'
const names = ['Снова', 'Трудно', 'Хорошо', 'Легко']
const titles:Partial<Record<Panel,string>> = { cards:'Репетитор', stats:'Статистика', settings:'Настройки', add:'Новая карточка', feedback:'Написать автору',library:'Наборы и поиск',choice:'Репетитор',pick:'Выбери набор',start:'Начальный уровень',guide:'Что есть в приложении' }
const interval = (raw:string) => raw.replace(/[\u2066-\u2069]/g,'').replace(/(mo|[smhdy])$/, key =>
  ({s:' с', m:' мин',h:' ч',d:' дн',mo:' мес',y:' г'}[key] || key))

function App(){
  const [invite,consume] = useState(invitation)
  const [state, snapshot] = useState<Snapshot>()
  const [panel, setPanel] = useState<Panel>(openFriends&&tg?.initData?'friends':'cards')
  const [overview,summary]=useState<Overview>()
  const [origin,source]=useState<HubPanel|'cards'>('home')
  const [intent,mode]=useState<Intent>('menu')
  const [show, reveal] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [outside, setOutside] = useState(false)
  const [draft, setDraft] = useState('')
  const [libraryMode, setLibrary] = useState<'browse'|'find'|'save'|'known'>('browse')
  const lock = useRef(false)
  const trail = useRef<Panel[]>([])
  useLaunchReady(Boolean(state || outside || error))
  const req = async (action='', params:Record<string,unknown>={},target:Panel='cards') => {
    if (lock.current) return
    lock.current = true
    setBusy(true); setError(''); setNotice('')
    try {
      const isLibrary = action==='/library'
      const plan = action==='/today'
      const post = plan ? params.goal!=null : !!action
      const resp = await fetchAgain(plan?'/api/today':isLibrary ? '/api/library' : '/api/vocabulary'+action, {
        headers: {'X-Telegram-Init-Data':tg?.initData || '', 'Content-Type':'application/json'},
        method: post ? 'POST':'GET',
        body: post ? JSON.stringify(plan?params:{version:state?.version,...params}):undefined,
        signal: AbortSignal.timeout(30000)
      })
      const data = await resp.json()
      if (resp.status === 401 && !tg?.initData && !state && /^[a-z0-9_]+bot$/i.test(botName)) {
        setOutside(true)
        return
      }
      if (!resp.ok) throw new Error(typeof data.detail==='string' ? data.detail : 'Проверь заполнение полей.')
      if(plan){
        summary(data)
        // The very first visit begins with the level, so nobody has to skip hundreds of simple words.
        if(!post&&target==='home'&&!overview&&data.state.needs_choice&&data.state.start===null&&!data.activeDays)target='start'
      }
      setAutoplay((isLibrary||plan ? data.state : data).autoplay)
      snapshot(isLibrary||plan ? data.state : data)
      reveal(action==='/undo')
      setPanel(target)
      if (action==='/add') setNotice('Карточка добавлена')
      if (action==='/pace') setNotice('Настройки сохранены')
      if (action==='/start') setNotice('Начинаем с уровня '+String(params.level))
      window.scrollTo(0,0)
    } catch (err) {
      setError(err instanceof Error && err.name==='Error' ? err.message :
        !state && action==='/today' ? 'Не удалось загрузить план. Проверь соединение и попробуй ещё раз.' :
        action==='/pace' ? 'Не удалось подтвердить сохранение. Обнови настройки или попробуй ещё раз.' :
        'Не удалось получить ответ. Обнови карточку, чтобы проверить результат.')
      if (action==='/pace'||action==='/known'||action==='/restore') window.scrollTo(0,0)
    } finally {
      lock.current=false
      setBusy(false)
    }
  }
  useAutoSpeech(state?.card?.audio ?? state?.card?.wordAudio, state?.version, panel==='cards'&&!state?.needs_choice)
  useEffect(()=>{
    // Invitations and notifications open without loading or creating an Anki collection.
    if(!openFriends||!tg?.initData)void req('/today',{},openFriends?'friends':'home')
  },[])
  async function sendFeedback(){
    if (lock.current || !draft.trim()) return
    lock.current=true
    setBusy(true);setError('')
    try {
      const resp = await fetch('/api/feedback', {
        headers:{'X-Telegram-Init-Data':tg?.initData || '', 'Content-Type':'application/json'},
        method:'POST', body:JSON.stringify({text:draft.trim()}),signal:AbortSignal.timeout(15000)
      })
      const result = await resp.json()
      if (!resp.ok) {
        setError(typeof result.detail==='string' ? result.detail : 'Проверь длину сообщения.')
        return
      }
      setDraft('')
      open('cards')
      setNotice('Спасибо! Отзыв №'+result.id+' сохранён для автора.')
    } catch {
      setError('Не удалось подтвердить отправку. Текст остался в форме.')
    } finally {
      lock.current=false;setBusy(false)
    }
  }
  function open(next: Panel) {
    setPanel(next);setError('');setNotice('');window.scrollTo(0,0)
  }
  function library(mode:'browse'|'find'|'save'|'known'){
    if(panel==='cards')source('cards')
    setLibrary(mode)
    open('library')
  }
  const hub = (p:Panel):p is HubPanel => p==='home'||p==='practice'||p==='stats'||p==='mistakes'
  const home=()=>void req('/today',{},'home')
  const leave=()=>{ if(origin==='cards')void req(); else void req('/today',{},origin) }
  function go(to:Course, initial:Intent='menu'){
    if(busy)return
    if(hub(to)){trail.current=[];void req('/today',{},to);return}
    if(to==='start'||to==='guide'){
      // These two screens open from many places and from each other.
      if(panel!==to)trail.current.push(panel)
      if(overview)open(to);else void req('/today',{},to)
      return
    }
    source(hub(panel)?panel:panel==='guide'?'home':'cards')
    trail.current=[]
    mode(initial)
    if(to==='library')library(initial==='known'?'known':'browse')
    else open(to)
  }
  const card=state?.card
  const previous=state?.known_undo
  const undoKnown=previous&&<div className="known-undo" role="status">
    <span><b lang="en">{previous.word}</b> в «Уже знаю»</span>
    <button type="button" disabled={busy} onClick={()=>void req('/restore',{cid:previous.id})}>
      <RotateCcw size={15}/>Отменить</button>
  </div>
  const markKnown=card&&!card.review&&<button type="button" className="mark-known" disabled={busy}
    onClick={()=>void req('/known')}><CircleCheck size={18}/>Уже знаю</button>
  // The API only returns escaped text and a small list of formatting tags.
  const [answer,...sections]=(card?.back || '').split(/<br>\s*<br>/i)
  const reviewing = panel==='cards'
  const choosing = panel==='choice' || (reviewing && state?.needs_choice)
  const studyAll = () => req('/library',{action:'study',key:'all'})
  const back = () => {
    if(panel==='pick'&&!state?.needs_choice){open('choice');return}
    if(panel==='start'||panel==='guide'){
      const last=trail.current.pop()??'home'
      if(hub(last))void req('/today',{},last)
      else if(last==='cards')void req()
      else open(last)
      return
    }
    if(reviewing)home()
    else if(panel==='choice'||panel==='add')open('cards')
    else if(origin==='cards')open('cards')
    else leave()
  }
  const child={initData:tg?.initData||'',close:leave}
  const alert=error&&<div className="message" role="alert">{error}
    <button disabled={busy} onClick={home}>Обновить</button></div>
  if(overview&&hub(panel))return <main>
    {alert}
    <Today d={overview} initData={tg?.initData||''} screen={panel} go={go} busy={busy} feedback={!!tg?.initData}
      setGoal={goal=>void req('/today',{goal},'home')}/>
  </main>
  if(panel==='course')return <main>{alert}<GrammarCourse {...child} quick={intent==='next'}
    short={()=>{mode('menu');open('grammar')}}/></main>
  if(panel==='grammar')return <main>{alert}<Grammar {...child} course={()=>{mode('menu');open('course')}}
    initial={intent==='review'||intent==='errors'||intent==='next'||intent==='remember'?intent:'roadmap'}/></main>
  if(panel==='diary')return <main>{alert}<CourseDiary {...child} course={()=>{mode('menu');open('course')}}/></main>
  if(panel==='drills')return <main>{alert}<Drills {...child}
    initial={intent==='quick'||intent==='errors'?intent:'menu'}/></main>
  if(panel==='dialogues')return <main>{alert}<Dialogues {...child} initial={intent==='next'?'next':'menu'}/></main>
  if(panel==='reading')return <main>{alert}<Reading {...child}/></main>
  if(panel==='friends')return <main>{alert}<Friends {...child} botName={botName}
    invite={invite} close={()=>{consume('');leave()}}
    share={url=>tg?.openTelegramLink?tg.openTelegramLink(url):location.assign(url)}/></main>
  return <main>
    <header>
      {reviewing && !state ? <div className="logo"><Layers size={24} /></div> :
        <button className="icon" aria-label="Назад" disabled={busy} onClick={back}><ArrowLeft/></button>}
      <div className="title"><h1>{titles[panel]}</h1>
        <small>{!tg?.initData && state?'Локальная версия':'Английский'}</small></div>
      {reviewing && state && !choosing && <div className="tools">
        <button className="icon" aria-label="Добавить карточку" onClick={()=>open('add')}><Plus/></button>
        <button className="icon" aria-label="Статистика" disabled={busy} onClick={()=>go('stats')}><ChartNoAxesColumn/></button>
        <button className="icon" aria-label="Настройки" disabled={busy} onClick={()=>go('settings')}><Settings2/></button>
      </div>}
    </header>
    {error && <div className="message" role="alert">{error}
      {panel!=='feedback' && <button onClick={()=>panel==='settings'?req('',{},'settings'):state?req():home()} disabled={busy}>Обновить</button>}</div>}
    {notice && <div role="status" className="message">{notice}<button aria-label="Закрыть" onClick={()=>setNotice('')}><X size={18}/></button></div>}
    {outside && <>
      <section className="surface review">
        <div className="line deck"><span><BookOpen size={16}/>Пробная карточка</span></div>
        <div className="question" lang="en">We just <b>caught</b> the last train.</div>
        {show ? <div className="short" aria-live="polite"><b>catch a train</b> — успеть на поезд<br/>
          <p>Мы едва успели на последний поезд.</p></div> :
          <button className="link" onClick={()=>reveal(true)}>Показать ответ</button>}
      </section>
      <div className="entry">
        <a className="primary" href={'https://t.me/'+botName+(invite?'?start=friend_'+invite:'')}>Открыть в Telegram</a>
        <p>В чате нажми «Запустить», затем «Открыть карточки». В твоём профиле сохранятся оценки и расписание повторений.</p>
      </div>
    </>}
    {!state && !error && !outside && <p className="empty" role="status">Собираем план…</p>}
    {state && choosing && <section className="choice" aria-labelledby="start-title">
      <h2 id="start-title">С чего начнём?</h2>
      <p>Выбери, откуда брать новые слова. Знакомые слова из всей колоды будем повторять по расписанию.</p>
      <button className="surface option" disabled={busy} onClick={state.needs_choice?()=>go('start'):studyAll}>
        <span className="option-art"><Layers size={28}/></span>
        <span>Основная колода<small>{cardCount(state.main_count)} из разных тем. {state.needs_choice?'Дальше выберешь, с какого уровня начать.':'Новые фразовые глаголы учим отдельно.'}</small></span>
        <ChevronRight size={20}/>
      </button>
      <button className="surface option" disabled={busy} onClick={()=>go('pick')}>
        <span className="option-art"><PanelsTopLeft size={27}/></span>
        <span>Выбрать набор<small>Выбери уровень, тему, цель или фразовые глаголы.</small></span>
        <ChevronRight size={20}/>
      </button>
      <button className="surface option" disabled={busy} onClick={()=>go('grammar')}>
        <span className="option-art"><BookOpen size={27}/></span>
        <span>Грамматика<small>Разбери правило на примере и попробуй применить его в жизни.</small></span>
        <ChevronRight size={20}/>
      </button>
      <p className="choice-note">Источник новых слов можно сменить в «Наборах». Прогресс сохранится.</p>
    </section>}
    {state && reviewing && !choosing && <>
      <div className="library-bar">
        <button onClick={()=>library('browse')} disabled={busy}><LibraryBig size={18}/>Наборы</button>
        <button onClick={()=>library('find')} disabled={busy}><Search size={17}/>Поиск</button>
        <button onClick={()=>go('grammar')} disabled={busy}><BookOpen size={18}/>Грамматика</button>
      </div>
      {state.active!=='all' && <div className="scope">
        <span>{card?.review?'Новые из набора «'+state.deck+'»':'Повторения из всей колоды'}</span>
        <button disabled={busy} onClick={studyAll}>Основная колода <ChevronRight size={15}/></button>
      </div>}
      <div className="counts">{['Новые','В работе','Повторить'].map((label,i)=>
        <span key={label}><i/>{label} <b>{state.counts[i]}</b></span>)}</div>
      {card ? <>
        <section className={'surface review '+(show?'revealed':'')} key={state.version}>
          <div className="line deck"><span><BookOpen size={16}/>{card.review?'Повторение · вся колода':state.deck}</span>
            <button className="tag" aria-label="Сохранить в набор" disabled={busy} onClick={()=>library('save')}>
              <Bookmark size={19} fill={card.mine?.length?'currentColor':'none'}/></button>
          </div>
          <div className="question" lang="en" dangerouslySetInnerHTML={{__html:card.front}}/>
          {(card.audio || card.wordAudio) && <div className="card-sound">
            <SpeakPair src={card.audio ?? card.wordAudio}>{card.audio ? 'Фраза' : 'Послушать'}</SpeakPair></div>}
          {!show && <div className="hint">{card.dialog?'Вспомни смысл выделенной реплики':'Вспомни значение выделенного слова'}</div>}
          {show && <div className="answer">
            <Drawing id={card.icon} size={84}/>
            <div className="short" aria-live="polite" dangerouslySetInnerHTML={{__html:answer}}/>
            {card.audio && card.wordAudio && !card.dialog && <div className="word-sound"><Speak src={card.wordAudio}>{card.word}</Speak></div>}
            {sections.length>0 && <details open><summary>Разбор и примеры <ChevronDown size={18}/></summary>
              {sections.map((text,i)=><div key={i} className="explain" dangerouslySetInnerHTML={{__html:text}}/>)}
              <button className="link" onClick={e=>{e.currentTarget.closest('details')!.open=false;window.scrollTo(0,0)}}>
                <ChevronsUp size={16}/>Свернуть</button>
            </details>}
          </div>}
        </section>
        <div className="actions">
          {!show ? <div className="front-actions">
            <button className="primary" disabled={busy} onClick={()=>{reveal(true);tg?.HapticFeedback?.selectionChanged()}}>Показать ответ</button>
            {markKnown}
          </div> : <>
            <div className="rates">{names.map((name,i)=><button key={name} disabled={busy}
              onClick={()=>{void req('/answer',{rating:i+1});tg?.HapticFeedback?.selectionChanged()}}>
              {name}<span>{interval(card.intervals[i])}</span></button>)}</div>
            {markKnown}
          </>}
          {undoKnown||(!show&&!card.review&&!state.known_count&&<p className="known-hint">Слово из «Уже знаю» не займёт место в дневном лимите и не придёт на повторение.</p>)}
          {!show&&!card.review&&state.known_count>=3&&state.start===null&&
            <button className="skip-level" disabled={busy} onClick={()=>go('start')}>Много знакомых слов? Пропусти уровень</button>}
        </div>
      </> : <div className="surface empty queue-done">
        <CircleCheck size={42}/><h2>Сейчас всё повторено</h2>
        {undoKnown}
        {state.active!=='all'&&!state.extra_options.length&&
          <p>В наборе «{state.deck}» сейчас нет доступных новых карточек.</p>}
        <p>Ответов сегодня — {state.week[6].reviews}</p>
        {state.extra_options.length>0&&<section className="extra-cards" aria-labelledby="extra-title">
          <h3 id="extra-title">Взять ещё новых карточек?</h3>
          <p>{state.active==='all'?'Основная колода':state.deck}</p>
          <div className="extra-amounts">
            {state.extra_options.map(n=><button type="button" disabled={busy} key={n}
              aria-label={'Взять ещё на сегодня · '+cardCount(n)}
              onClick={()=>void req('/extra',{amount:n})}>+{n}</button>)}
          </div>
          <small>{state.daily?'Только на сегодня. Обычный темп сохранится.':'Завтра снова только повторения.'}</small>
        </section>}
        <button className="primary" disabled={busy} onClick={home}>К плану на сегодня</button>
        <button className="link" disabled={busy} onClick={()=>req()}>Проверить очередь</button>
        {state.active!=='all'&&<button className="link" disabled={busy} onClick={()=>library('browse')}>Сменить набор</button>}
      </div>}
      {state.sound && card && <AutoplayChoice initData={tg?.initData||''}/>}
      <footer>
        <button disabled={busy} onClick={home}>К плану · {state.week[6].reviews}</button>
        {tg?.initData && <button onClick={()=>open('feedback')} disabled={busy}><MessageCircle size={16}/>Отзыв</button>}
        {state.undo && <button disabled={busy} onClick={()=>req('/undo')}><RotateCcw size={15}/>Отменить оценку</button>}
      </footer>
    </>}
    {state && (panel==='library'||panel==='pick') && <Library state={state} initData={tg?.initData||''}
      quick={panel==='pick'} focus={panel==='library'&&libraryMode==='find'}
      known={panel==='library'&&libraryMode==='known'}
      current={panel==='library'&&libraryMode==='save'?state.card?.id:undefined} close={back}
      update={(next,study)=>{snapshot(next);if(next.card?.id!==card?.id||study)reveal(false);if(study)open('cards')}}/>}
    {state && panel==='feedback' && <form className="surface panel" onSubmit={event=>{
      event.preventDefault()
      void sendFeedback()
    }}>
      <label>Что стоит улучшить?
        <textarea rows={6} maxLength={1500} required value={draft}
          onChange={e=>setDraft(e.target.value)} placeholder="Ошибка в карточке, идея или вопрос…"/>
      </label>
      <div className="line"><p>Отзыв увидит автор приложения.</p><small>{draft.length}/1500</small></div>
      <p>Отправится только текст. Если хочешь получить ответ, добавь свой @username. Не указывай пароли и личные данные.</p>
      <button className="primary" type="submit" disabled={busy||!draft.trim()}><MessageCircle size={19}/>{busy?'Отправляем…':'Отправить отзыв'}</button>
    </form>}
    {state && panel==='start' && <StartLevel initData={tg?.initData||''} busy={busy} first={state.needs_choice}
      choose={level=>void req('/start',{level},trail.current.pop()==='settings'?'settings':'cards')} guide={()=>go('guide')}/>}
    {overview && panel==='guide' && <Guide d={overview} go={go} level={()=>go('start')}/>}
    {state && panel==='settings' && <Pace key={state.version} initData={tg?.initData||''} state={state} busy={busy}
      save={values=>void req('/pace',values,'settings')} edit={()=>setNotice('')}
      choose={()=>open('choice')} level={()=>go('start')} guide={()=>go('guide')} feedback={tg?.initData?()=>open('feedback'):undefined}/>}
    {state && panel==='add' && <form className="surface panel" onSubmit={event=>{
      event.preventDefault()
      void req('/add',Object.fromEntries(new FormData(event.currentTarget)))
    }}>
      <label>Пример на английском<textarea rows={3} name="sentence" placeholder="The water is still warm." maxLength={300} required/></label>
      <label>Что выделить<input name="word" placeholder="warm" maxLength={100} required/></label>
      <label>Перевод и пояснение<textarea rows={4} name="answer" placeholder="прил. тёплый" maxLength={2000} required/></label>
      <button className="primary" disabled={busy}><Plus size={18}/>Добавить в колоду</button>
    </form>}
  </main>
}
createRoot(document.getElementById('root')!).render(<App/>)
