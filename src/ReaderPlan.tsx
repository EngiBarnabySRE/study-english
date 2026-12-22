import {useEffect, useState} from 'react'
import {Bookmark, Check, ChevronDown, ChevronLeft, ChevronRight, Clock3, Layers, Search, X} from 'lucide-react'
import type {TextDay} from './Reading'
import './reader-plan.css'
import { fetchAgain } from './net'

export type Level = 'A1'|'A2'|'B1'|'B2'
type Length = 'any'|'quick'|'normal'|'deep'|'long'|'3'|'5'|'10'|'20'
export type Plan = {
  level:Level, length:Length, difficulty:'easy'|'comfort'|'challenge', topics:string[],
  genres:string[], speed:number, anki:boolean, bias:-1|0|1
}
type Item = {
  key:string, title:string, level:string, topic:string, genre:string, words:number, read:boolean, minutes:number
}
export type Suggestion = Item & {matches:string[],weak:string[],fit:boolean,grammar:boolean}
export type Rating = 'easy'|'right'|'hard'
type Load = (payload:Record<string,unknown>)=>void
type Base = {a:TextDay, busy:boolean, load:Load}
type Labels = Record<string,string>
type Browse = {query:string, level:'all'|Level, topic:string, genre:string, length:Length,
  unread:boolean, bookmarked:boolean, offset:number}
type Results = {total:number, items:Item[], bounds:[number,number]}
export const defaultBrowse:Browse = {query:'', level:'all', topic:'all', genre:'all',
  length:'any', unread:false, bookmarked:false, offset:0}
const batch = 24
const levels:Level[] = ['A1','A2','B1','B2']
const sizes = ['quick','normal','deep','long'] as const
const minutes = ['3','5','10','20'] as const
const labels = ['Короткий','Средний','Подробный','Длинный']
const limits = {
  A1:[1,60,100,150,250], A2:[50,100,200,300,500],
  B1:[100,150,350,500,800], B2:[150,250,500,800,1500]
}
const difficulty = {easy:'Полегче', comfort:'Комфортно', challenge:'Посложнее'}
const plural = new Intl.PluralRules('ru')

export function wordCount(n:number){
  const form=plural.select(n)
  return n+(form==='one'?' слово':form==='few'?' слова':' слов')
}
export const numberText = (n:number)=>n.toLocaleString('ru')
export const lengthLabel = (length:Length)=>length==='any'?'Любая длина':
  Number(length)?length+' мин':labels[sizes.findIndex(key=>key===length)]

function range(level:Level,i:number) {
  const row=limits[level]
  return (row[i]+(i?1:0))+'–'+row[i+1]+' слов'
}
function LengthOptions({level,compact=false}:{level:Level,compact?:boolean}){
  return <>
    <option value="any">Любая длина</option>
    <optgroup label={'По объёму · '+level}>
      {sizes.map((key,i)=><option key={key} value={key}>{labels[i]}{!compact?' · '+range(level,i):''}</option>)}
    </optgroup>
    <optgroup label="По времени">
      {minutes.map(time=><option key={time} value={time}>≈ {time} мин</option>)}
    </optgroup>
  </>
}

const entries = (items:Labels)=>Object.entries(items).filter(([key])=>key!=='all')
function Interests({title,all,labels,values,select}:{
  title:string,all:string,labels:Labels,values:string[],select:(values:string[])=>void
}){
  const options=entries(labels)
  const toggle=(key:string)=>{
    const next=values.includes(key)?values.filter(x=>x!==key):[...values,key]
    select(next.length===options.length?[]:next)
  }
  return <details className="rp-interests">
    <summary><span>{title}<small>{values.length?values.map(key=>labels[key]).join(', '):all}</small></span>
      <ChevronDown size={18}/></summary>
    <div className="rp-chips" role="group" aria-label={title}>
      <button type="button" aria-pressed={!values.length} onClick={()=>select([])}>{all}</button>
      {options.map(([key,text])=><button type="button" key={key} aria-pressed={values.includes(key)}
        onClick={()=>toggle(key)}>{values.includes(key)&&<Check size={15}/>}{text}</button>)}
    </div>
  </details>
}

export function CurrentLevel({a,busy,load}:Base){
  const [expanded,toggle]=useState(false)
  return <section className="rp-current">
    <div className="line"><b>Твой уровень · {a.level}</b>
      <button className="link" disabled={busy} aria-expanded={expanded} aria-controls="rp-levels"
        onClick={()=>toggle(!expanded)}>Сменить уровень <ChevronDown size={16}/></button></div>
    <small>Доступны уровни A1–B2. Темы и жанры сохранятся.</small>
    <div id="rp-levels" hidden={!expanded}>
      <div className="rp-buttons" role="group" aria-label="Выбери уровень чтения">
        {levels.map(level=><button key={level} aria-pressed={a.level===level} disabled={busy}
          onClick={()=>{toggle(false);if(a.level!==level)load({action:'level',level})}}>{level}</button>)}
      </div>
      <p>Выбери уровень, и мы сразу откроем текст из твоего плана.</p>
    </div>
  </section>
}

export function ReaderPlan({a,busy,load}:Base){
  const [plan,setPlan]=useState(a.plan)
  const [speed,setSpeed]=useState(String(a.plan.speed))
  const [kind,setKind]=useState<TextDay['mode']>(a.mode==='auto'?'personal':a.mode)
  const [topic,setTopic]=useState(a.topic)
  const [book,setBook]=useState(a.pinned||a.book||a.books[0]?.key||'')
  const change=(patch:Partial<Plan>)=>setPlan(p=>({...p,...patch}))
  const previousTopics=Object.entries(a.topics).filter(([key])=>key==='all'||
    (kind==='feature'?a.features:a.library).some(item=>item.topic===key))
  const previousTopic=previousTopics.some(([key])=>key===topic)?topic:'all'
  const personal=kind==='personal'
  const validSpeed=Number.isInteger(Number(speed))&&Number(speed)>=30&&Number(speed)<=300
  const target=Number(plan.length)*Number(speed)
  return <form className="rp-plan" onSubmit={e=>{
    e.preventDefault()
    if(personal)load({action:'plan',plan:{...plan,speed:Number(speed)}})
    else load({action:'settings',kind,book:kind==='book'?book:'',topic:previousTopic,level:plan.level})
  }}>
    <div className="surface reader-settings">
      <label>План чтения<select name="kind" value={kind} onChange={e=>setKind(e.target.value as TextDay['mode'])}>
        <option value="personal">Персональный подбор</option>
        <option value="auto">По уровню</option>
        <option value="short">Короткий рассказ</option>
        <option value="feature">Большой выпуск</option>
        {!!a.books.length&&<option value="book">Читать книгу по частям</option>}
      </select></label>
      <label>Сменить уровень · A1–B2<select aria-label="Уровень текста" name="level" value={plan.level}
        onChange={e=>change({level:e.target.value as Level})}>
        {levels.map(level=><option key={level}>{level}</option>)}
      </select></label>
      {personal?<div>
        <label>Длина текста<select name="length" value={plan.length}
          onChange={e=>change({length:e.target.value as Length})}>
          <LengthOptions level={plan.level}/>
        </select></label>
        {validSpeed&&target>0&&<p className="rp-estimate">Ориентир при твоей скорости — {Math.ceil(target*4/5)}–{Math.floor(target*6/5)} слов.</p>}
      </div>:kind==='book'?<>
        <label>Книга<select name="book" value={book} onChange={e=>setBook(e.target.value)}>
          {a.books.map(b=><option key={b.key} value={b.key}>{b.title}</option>)}
        </select></label>
        <p>Начнём с закладки. После проверки ответов перейдём к следующей части. В книге сохраняется язык оригинала.</p>
      </>:<>
        <label>Тема дня<select name="topic" value={previousTopic} onChange={e=>setTopic(e.target.value)}>
          {previousTopics.map(([key,label])=><option key={key} value={key}>{label}</option>)}
        </select></label>
        <p>{kind==='short'?'Короткие истории с переводом по абзацам.':
          kind==='feature'?'Истории уровня B1–B2 на 700–900 слов с вопросами и словарём.':
          'На A1 и A2 начнём с коротких рассказов. На B1 и B2 добавим большие выпуски.'}</p>
      </>}
    </div>
    {personal&&<>
      <section className="surface rp-choice">
        <h2>Сложность</h2>
        <div className="rp-buttons" role="group" aria-label="Сложность">
          {(Object.keys(difficulty) as Plan['difficulty'][]).map(key=><button type="button" key={key}
            aria-pressed={key===plan.difficulty} onClick={()=>change({difficulty:key})}>{difficulty[key]}</button>)}
        </div>
        <p>После чтения отмечай, насколько легко было понять текст. Твои оценки помогут выбрать следующие материалы.</p>
        <label className="rp-speed">Скорость чтения
          <input type="number" min={30} max={300} step={1} inputMode="numeric" name="speed"
            value={speed} required aria-describedby="speed-unit" onChange={e=>setSpeed(e.target.value)}/>
        </label>
        <small id="speed-unit">От 30 до 300 слов в минуту. По этому числу считаем время чтения.</small>
      </section>
      <section className="surface rp-choice">
        <h2>Интересы</h2>
        <p>Можно выбрать несколько тем и жанров. Если точного совпадения нет, предложим близкий вариант и отметим его.</p>
        <Interests title="Темы" all="Все темы" labels={a.topics} values={plan.topics}
          select={topics=>change({topics})}/>
        <Interests title="Жанры" all="Все жанры" labels={a.genres} values={plan.genres}
          select={genres=>change({genres})}/>
      </section>
      <label className="surface rp-anki">
        <Layers size={21}/>
        <span>Слова из моих карточек Anki<small>Предлагать тексты со словами, которые я уже учу в приложении.</small></span>
        <input type="checkbox" name="anki" checked={plan.anki} onChange={e=>change({anki:e.target.checked})}/>
      </label>
    </>}
    <div className="actions"><button className="primary" disabled={busy||(personal&&!validSpeed)}>Применить</button></div>
  </form>
}

export function Matching({matches,weak,fit,grammar}:{
  matches:string[],weak:string[],fit:boolean|null,grammar?:boolean
}){
  const regular=matches.filter(w=>!weak.includes(w))
  return <>
    {fit===false&&<small className="rp-partial">Частичное совпадение с планом</small>}
    {!!regular.length&&<small>Из Anki · <span lang="en">{regular.join(', ')}</span></small>}
    {!!weak.length&&<small className="rp-weak">Сложные слова из Anki · <span lang="en">{weak.join(', ')}</span></small>}
    {grammar&&<small>Есть грамматика из твоих занятий</small>}
  </>
}

function Result({item,a,busy,load,suggestion}:Base&{item:Item,suggestion?:Suggestion}){
  return <button disabled={busy} onClick={()=>load({action:'open',key:item.key})}>
    <span>
      <span lang="en">{item.title}</span>
      <small>{[item.level,a.topics[item.topic],a.genres[item.genre]].filter(Boolean).join(' · ')}</small>
      <small className="rp-timing"><Clock3 size={14}/>{item.minutes} мин · {wordCount(item.words)}
        {item.key===a.today&&' · Сегодня'}</small>
      {suggestion&&<Matching {...suggestion}/>}
    </span>
    {a.marked.includes(item.key)?<Bookmark aria-label="Закладка"/>:item.read?<Check aria-label="Прочитано"/>:<ChevronRight/>}
  </button>
}

export function Recommendations({a,busy,load}:Base){
  const [more,expand]=useState(false)
  if(!a.suggestions.length)return null
  return <section className="rp-suggestions">
    <h2>Для тебя</h2>
    <div className="surface shelf">
      {a.suggestions.slice(0,more?5:3).map(item=>
        <Result key={item.key} item={item} suggestion={item} a={a} busy={busy} load={load}/>)}
    </div>
    {a.suggestions.length>3&&<button className="link" onClick={()=>expand(!more)} aria-expanded={more}>
      {more?'Свернуть':'Ещё рекомендации'}<ChevronDown size={17}/></button>}
  </section>
}

export function Rate({a,busy,load}:Base){
  const values={easy:'Легко',right:'В самый раз',hard:'Сложно'}
  return <div className="rp-rate">
    <h3>Как тебе текст?</h3>
    <div className="rp-buttons" role="group" aria-label="Оценить сложность текста">
      {(Object.keys(values) as Rating[]).map(rating=><button key={rating} disabled={busy}
        aria-pressed={a.rating===rating}
        onClick={()=>load({action:'rate',key:a.key,level:a.level,rating})}>{values[rating]}</button>)}
    </div>
    <p role="status">{a.rating?'Оценка сохранена. Можешь изменить её.':'Оценка поможет подбирать следующие тексты.'}</p>
  </div>
}

export function Catalog({a,busy,load,initData,filters,update}:Base&{
  initData:string,filters:Browse,update:(filters:Browse)=>void
}){
  const [results,show]=useState<Results>()
  const [error,fail]=useState('')
  const [retry,reload]=useState(0)
  const [personal,showPersonal]=useState(false)
  const {query,genre,topic,length,level,offset,unread,bookmarked}=filters
  const filtered=!!(query||genre!=='all'||topic!=='all'||length!=='any'||level!=='all'||unread||bookmarked)
  const change=(patch:Partial<Browse>)=>update({...filters,offset:0,...patch})
  const page=(offset:number)=>{change({offset});window.scrollTo(0,0)}

  useEffect(()=>{
    const abort=new AbortController()
    let active=true
    show(undefined)
    fail('')
    async function fetchPage(){
      const timeout=setTimeout(()=>abort.abort(),20000)
      try{
        const res=await fetchAgain('/api/reading',{
          method:'POST',headers:{'Content-Type':'application/json','X-Telegram-Init-Data':initData},
          body:JSON.stringify({action:'browse',...filters,query:filters.query.trim()}),signal:abort.signal
        },true)
        const data=await res.json()
        if(!res.ok)throw new Error(typeof data.detail==='string'?data.detail:'Не удалось открыть каталог.')
        if(!active)return
        if(!data.items.length&&filters.offset>0&&data.total>0){
          update({...filters,offset:Math.floor((data.total-1)/batch)*batch})
        }else show(data)
      }catch(e){
        if(active)fail(e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Попробуй ещё раз.')
      }finally{clearTimeout(timeout)}
    }
    const delay=setTimeout(fetchPage,filters.query?250:0)
    return ()=>{active=false;clearTimeout(delay);abort.abort()}
  },[filters,initData,retry,update])
  return <>
    <CurrentLevel a={a} busy={busy} load={load}/>
    {!filtered&&!offset&&!!a.suggestions.length&&<details className="rp-discover"
      onToggle={e=>showPersonal(e.currentTarget.open)}>
      <summary>Рекомендации для тебя <ChevronDown size={17}/></summary>
      {personal&&<Recommendations a={a} busy={busy} load={load}/>}
    </details>}
    <div className="r-search rp-search">
      <Search size={18}/>
      <input type="search" aria-label="Поиск в библиотеке" autoComplete="off" maxLength={100}
        value={query} placeholder="Поиск по библиотеке" onChange={e=>change({query:e.target.value})}/>
      {!!query&&<button aria-label="Очистить поиск" onClick={()=>change({query:''})}><X size={18}/></button>}
    </div>
    <div className="rp-filters">
      <label>Уровень текста<select aria-label="Фильтр по уровню" value={level}
        onChange={e=>change({level:e.target.value as Browse['level']})}>
        <option value="all">Все уровни</option>
        {levels.map(key=><option key={key}>{key}</option>)}
      </select></label>
      <label>Тема<select aria-label="Фильтр по теме" value={topic} onChange={e=>change({topic:e.target.value})}>
        <option value="all">Все темы</option>
        {entries(a.topics).map(([key,text])=><option key={key} value={key}>{text}</option>)}
      </select></label>
      <label>Жанр<select aria-label="Фильтр по жанру" value={genre} onChange={e=>change({genre:e.target.value})}>
        <option value="all">Все жанры</option>
        {entries(a.genres).map(([key,text])=><option key={key} value={key}>{text}</option>)}
      </select></label>
      <label>Длина<select aria-label="Фильтр по длине" value={length}
        onChange={e=>change({length:e.target.value as Length})}>
        <LengthOptions level={level==='all'?a.plan.level:level} compact/>
      </select></label>
    </div>
    <div className="rp-chips rp-switches">
      <button aria-pressed={unread} onClick={()=>change({unread:!unread})}>
        {unread&&<Check size={15}/>}Не прочитано</button>
      <button aria-pressed={bookmarked} onClick={()=>change({bookmarked:!bookmarked})}>
        <Bookmark size={15}/>Закладки</button>
    </div>
    {results&&length!=='any'&&<small className="rp-bounds">{results.bounds[0]}–{results.bounds[1]} слов
      {Number(length)>0?' · '+a.plan.speed+' слов/мин':''}</small>}
    <div className="line rp-status">
      <small role="status">{results?'Найдено · '+numberText(results.total):!error?'Ищем тексты…':''}</small>
      {filtered&&<button className="link" onClick={()=>update(defaultBrowse)}>Сбросить фильтры</button>}
    </div>
    {error&&<div role="alert" className="message">{error}<button onClick={()=>reload(n=>n+1)}>Повторить</button></div>}
    {results&&(!results.total?<div className="surface rp-empty">
      <h2>{bookmarked?'Нет подходящих закладок':'Ничего не нашлось'}</h2>
      <p>{bookmarked?'Поставь закладку у абзаца в тексте или убери другие фильтры.':
        'Попробуй изменить уровень или длину. Здесь показаны только точные совпадения.'}</p>
    </div>:<>
      <div className="surface shelf rp-results">
        {results.items.map(item=><Result key={item.key} item={item} a={a} busy={busy} load={load}/>)}
      </div>
      {results.total>batch&&<div className="line rp-pager">
        <button disabled={busy||offset===0} onClick={()=>page(Math.max(0,offset-batch))}>
          <ChevronLeft size={16}/>Назад
        </button>
        <select aria-label="Страница библиотеки" value={offset} onChange={e=>page(Number(e.target.value))}>
          {Array.from({length:Math.ceil(results.total/batch)},(_,i)=>
            <option key={i} value={i*batch}>{i+1} из {Math.ceil(results.total/batch)}</option>)}
        </select>
        <button disabled={busy||offset+batch>=results.total} onClick={()=>page(offset+batch)}>
          Дальше<ChevronRight size={16}/>
        </button>
      </div>}
    </>)}
  </>
}
