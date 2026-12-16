/// <reference types="vite/client" />
import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ArrowLeft, BookOpen, ChartNoAxesColumn, Check, ChevronDown, ChevronsUp, CircleCheck, Layers, MessageCircle, Plus, RotateCcw, Settings2, X } from 'lucide-react'
import './style.css'
import { Bookmark, LibraryBig, Search } from 'lucide-react'
import { Drawing, Library } from './Library'

type Telegram = {
  initData: string
  ready(): void
  expand(): void
  HapticFeedback?: { selectionChanged(): void }
}
const tg = (window as Window & {Telegram?: {WebApp?: Telegram}}).Telegram?.WebApp
const botName = (import.meta.env.VITE_BOT_USERNAME ?? '').replace(/^@/, '')
tg?.ready()
tg?.expand()

export type Snapshot = {
  active: string
  version: string
  deck: string
  daily: number
  counts: number[]
  total: number
  seen: number
  week: {date: string, reviews: number}[]
  card: {id:number,icon?:string,mine?:string[],front: string, back: string, intervals: string[]} | null
  undo: boolean
}
type Panel = 'cards' | 'stats' | 'settings' | 'add' | 'feedback' | 'library'
const names = ['Снова', 'Трудно', 'Хорошо', 'Легко']
const titles = { cards:'Репетитор', stats:'Статистика', settings:'Настройки', add:'Новая карточка', feedback:'Написать автору',library:'Наборы и поиск' }
const interval = (raw:string) => raw.replace(/[\u2066-\u2069]/g,'').replace(/(mo|[smhdy])$/, key =>
  ({s:' с', m:' мин',h:' ч',d:' дн',mo:' мес',y:' г'}[key] || key))

function Statistics({state}: {state:Snapshot}) {
  const max = Math.max(...state.week.map(d=>d.reviews), 1)
  return <div className="surface panel">
    <p>Ответов сегодня</p><h2>{state.week[6].reviews}</h2>
    <div className="bars">{state.week.map(({date,reviews})=>
      <div key={date}><span>{reviews}</span><i style={{height:Math.max(reviews/max*97,3)}}/>
        {new Date(date+'T12:00').toLocaleDateString('ru',{weekday:'short'})}
      </div>)}</div>
    <div className="rule"/>
    <div className="line"><b>Уже встречались</b><span>{state.seen} из {state.total}</span></div>
    <progress max={state.total} value={state.seen} aria-label="Просмотренные карточки"/>
    <p>За день считаются все ответы, включая повторные. Новый день начинается в 4 утра по времени сервера.</p>
  </div>
}

function App(){
  const [state, snapshot] = useState<Snapshot>()
  const [panel, setPanel] = useState<Panel>('cards')
  const [show, reveal] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [outside, setOutside] = useState(false)
  const [draft, setDraft] = useState('')
  const [libraryMode, setLibrary] = useState<'browse'|'find'|'save'>('browse')
  const lock = useRef(false)
  const req = async (action='', params:Record<string,unknown>={}) => {
    if (lock.current) return
    lock.current = true
    setBusy(true); setError(''); setNotice('')
    try {
      const resp = await fetch('/api/vocabulary'+action, {
        headers: {'X-Telegram-Init-Data':tg?.initData || '', 'Content-Type':'application/json'},
        method: action ? 'POST':'GET',
        body: action ? JSON.stringify({version:state?.version,...params}):undefined,
        signal: AbortSignal.timeout(30000)
      })
      const data = await resp.json()
      if (resp.status === 401 && !tg?.initData && !state && /^[a-z0-9_]+bot$/i.test(botName)) {
        setOutside(true)
        return
      }
      if (!resp.ok) throw new Error(typeof data.detail==='string' ? data.detail : 'Проверь заполнение полей.')
      snapshot(data)
      reveal(action==='/undo')
      setPanel('cards')
      if (action==='/add') setNotice('Карточка добавлена')
      if (action==='/limit') setNotice('Лимит сохранён')
      window.scrollTo(0,0)
    } catch (err) {
      setError(err instanceof Error && err.name==='Error' ? err.message :
        'Не удалось получить ответ. Обнови карточку, чтобы проверить результат.')
    } finally {
      lock.current=false
      setBusy(false)
    }
  }
  useEffect(()=>{ void req() },[])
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
  function library(mode:'browse'|'find'|'save'){
    setLibrary(mode)
    open('library')
  }
  const card=state?.card
  // The API only returns escaped text and a small list of formatting tags.
  const [answer,...sections]=(card?.back || '').split(/<br>\s*<br>/i)
  const reviewing = panel==='cards'
  return <main>
    <header>
      {reviewing ? <div className="logo"><Layers size={24} /></div> :
        <button className="icon" aria-label="Назад" onClick={()=>open('cards')}><ArrowLeft/></button>}
      <div className="title"><h1>{titles[panel]}</h1>
        <small>{!tg?.initData && state?'Локальная версия':'Английский'}</small></div>
      {reviewing && state && <div className="tools">
        <button className="icon" aria-label="Добавить карточку" onClick={()=>open('add')}><Plus/></button>
        <button className="icon" aria-label="Статистика" onClick={()=>open('stats')}><ChartNoAxesColumn/></button>
        <button className="icon" aria-label="Настройки" onClick={()=>open('settings')}><Settings2/></button>
      </div>}
    </header>
    {error && <div className="message" role="alert">{error}
      {panel!=='feedback' && <button onClick={()=>req()} disabled={busy}>Обновить</button>}</div>}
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
        <a className="primary" href={'https://t.me/'+botName}>Открыть в Telegram</a>
        <p>В чате нажми «Запустить», затем «Открыть карточки». В твоём профиле сохранятся оценки и расписание повторений.</p>
      </div>
    </>}
    {!state && !error && !outside && <p className="empty" role="status">Открываем колоду…</p>}
    {state && reviewing && <>
      <div className="library-bar">
        <button onClick={()=>library('browse')} disabled={busy}><LibraryBig size={18}/>Наборы</button>
        <button onClick={()=>library('find')} disabled={busy}><Search size={17}/>Найти слово</button>
      </div>
      <div className="counts">{['Новые','В работе','Повторить'].map((label,i)=>
        <span key={label}><i/>{label} <b>{state.counts[i]}</b></span>)}</div>
      {card ? <>
        <section className={'surface review '+(show?'revealed':'')} key={state.version}>
          <div className="line deck"><span><BookOpen size={16}/>{state.deck}</span>
            <button className="tag" aria-label="Сохранить в набор" disabled={busy} onClick={()=>library('save')}>
              <Bookmark size={19} fill={card.mine?.length?'currentColor':'none'}/></button>
          </div>
          <div className="question" lang="en" dangerouslySetInnerHTML={{__html:card.front}}/>
          {!show && <div className="hint">Вспомни значение выделенного слова</div>}
          {show && <div className="answer">
            <Drawing id={card.icon} size={84}/>
            <div className="short" aria-live="polite" dangerouslySetInnerHTML={{__html:answer}}/>
            {sections.length>0 && <details><summary>Разбор и примеры <ChevronDown size={18}/></summary>
              {sections.map((text,i)=><div key={i} className="explain" dangerouslySetInnerHTML={{__html:text}}/>)}
              <button className="link" onClick={e=>{e.currentTarget.closest('details')!.open=false;window.scrollTo(0,0)}}>
                <ChevronsUp size={16}/>Свернуть</button>
            </details>}
          </div>}
        </section>
        <div className="actions">
          {!show ? <button className="primary" disabled={busy} onClick={()=>{reveal(true);tg?.HapticFeedback?.selectionChanged()}}>Показать ответ</button> :
            <div className="rates">{names.map((name,i)=><button key={name} disabled={busy}
              onClick={()=>{void req('/answer',{rating:i+1});tg?.HapticFeedback?.selectionChanged()}}>
              {name}<span>{interval(card.intervals[i])}</span></button>)}</div>}
        </div>
      </> : <div className="surface empty">
        <CircleCheck size={42}/><h2>{state.active!=='all'?state.deck:'Сейчас всё повторено'}</h2>
        {state.active!=='all'&&<p>В этом наборе пока нет карточек к повторению. Дневной лимит новых слов общий для всей колоды.</p>}
        <p>Ответов сегодня — {state.week[6].reviews}</p>
        <button className="link" disabled={busy} onClick={()=>req()}>Проверить очередь</button>
        {state.active!=='all'&&<button className="link" disabled={busy} onClick={()=>library('browse')}>Сменить набор</button>}
      </div>}
      <footer>
        <span>Сегодня · {state.week[6].reviews}</span>
        {tg?.initData && <button onClick={()=>open('feedback')} disabled={busy}><MessageCircle size={16}/>Отзыв</button>}
        {state.undo && <button disabled={busy} onClick={()=>req('/undo')}><RotateCcw size={15}/>Отменить оценку</button>}
      </footer>
    </>}
    {state && panel==='stats' && <Statistics state={state}/>}
    {state && panel==='library' && <Library state={state} initData={tg?.initData||''} focus={libraryMode==='find'}
      current={libraryMode==='save'?state.card?.id:undefined} close={()=>open('cards')}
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
    {state && panel==='settings' && <form className="surface panel" onSubmit={event=>{
      event.preventDefault()
      const number = Number(new FormData(event.currentTarget).get('number'))
      void req('/limit',{number})
    }}>
      <label>Новых карточек в день<input name="number" type="number" inputMode="numeric" defaultValue={state.daily} min="0" max="100" required/></label>
      <p>Поставь 0, чтобы только повторять знакомые слова.</p>
      <div className="rule"/><div className="line"><b>Алгоритм</b><span>FSRS · 90%</span></div>
      <p>Оценивай значение слова в самой фразе. Если ответ не вспомнился, нажми «Снова». Верный ответ с трудом — «Трудно». Уверенный ответ — «Хорошо». Сразу и без усилий — «Легко».</p>
      {tg?.initData && <p>В чате с ботом можно включить напоминания командой /remind 09:30 и получить свою колоду командой /export.</p>}
      {tg?.initData && <button className="link" type="button" onClick={()=>open('feedback')}><MessageCircle size={18}/>Написать автору</button>}
      <button className="primary" disabled={busy}><Check size={18}/>Сохранить</button>
    </form>}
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
