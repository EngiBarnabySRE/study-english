import {useEffect, useRef, useState} from 'react'
import {ArrowLeft,BookMarked,Bookmark,Check,ChevronRight,Languages,LibraryBig,SlidersHorizontal,X,BookOpen,Newspaper,Search} from 'lucide-react'
import {hush,learnVoices,recording,Speak,SpeakAll,useSound} from './Speak'
import './reading.css'
import { fetchAgain } from './net'
import {Catalog, CurrentLevel, defaultBrowse, lengthLabel, Matching, numberText, Rate, ReaderPlan, Recommendations,
  wordCount, type Plan, type Rating, type Suggestion} from './ReaderPlan'

type Word={focus:boolean,meaning:string,saved:boolean,seen:boolean,base?:string,other?:{word:string,meaning:string}}
type Part={en:string,ru:string,words:Record<string,Word>,chapter?:number}
type Shelf='catalog'|'short'|'feature'|'book'
type Item={topic:string,title:string,key:string,read:boolean,level?:string,words?:number}
type Edition={title:string,key:string,topic:string,level:string,total:number,position:number,author:string,read:number,url:string}
export type TextDay={
  plan:Plan, suggestions:Suggestion[], rating:Rating|null, count:number, genres:Record<string,string>,
  genre:string, fit:boolean|null, matches:string[], weak:string[],
  source:{title:string,url:string,notice?:string,license?:string,licenseUrl?:string}|null,
  recommendation:{key:string,title:string,count:number}|null,
  title:string,key:string,level:string,section:string,today:string,topic:string,topics:Record<string,string>,
  parts:Part[],library:Item[],features:Item[],books:Edition[],savedName:string,
  questions:{q:string,options:string[],correct?:number,why?:string}[],score:number|null,answers:number[]|null,
  mode:Exclude<Shelf,'catalog'>|'auto'|'personal',pinned:string,kind:Exclude<Shelf,'catalog'>|'article',difficulty?:string,book?:string,number?:number,
  totalWords:number,mark:number,marked:string[],note:string,open?:string,glossary:Record<string,string>
}
const plain=(s:string)=>s.toLowerCase().replaceAll('’',"'")
// Phrases of the glossary open as a whole, the rest of the text word by word.
function pieces(p:Part){
  const phrases=Object.keys(p.words).filter(w=>!/^[a-z']+$/.test(w)).sort((a,b)=>b.length-a.length)
    .map(w=>'\\b'+w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&').replaceAll("'","['’]")+"(?!['’]?[A-Za-z])")
  return p.en.split(new RegExp('('+[...phrases,"[A-Za-z]+(?:['’][A-Za-z]+)*"].join('|')+')','gi'))
}
const modes={catalog:'Все тексты',short:'Рассказы',feature:'Выпуски',book:'Книги'}
function ShelfList({a,shelf,load,busy}:{a:TextDay,shelf:Exclude<Shelf,'catalog'>,load:(d:Record<string,unknown>)=>void,busy:boolean}){
  const [topic,filter]=useState('all')
  const [search,query]=useState('')
  const [newOnly,only]=useState(false)
  const [limit,more]=useState(24)
  const matches=(i:Item|Edition)=> (topic==='all'||i.topic===topic)&&
      (i.title+' '+a.topics[i.topic]+('author' in i?' '+i.author:'')).toLowerCase().includes(search.trim().toLowerCase())
  const items=(shelf==='feature'?a.features:a.library).filter(i=>matches(i)&&(!newOnly||!i.read))
  const books=a.books.filter(b=>matches(b)&&(!newOnly||b.read<b.total))
  const list=(shelf==='feature'?a.features:shelf==='short'?a.library:a.books)
  const available=Object.entries(a.topics).filter(([k])=>k==='all'||list.some(i=>i.topic===k))
  const count=shelf==='book'?books.length:items.length
  return <>
    <p>{shelf==='book'?'Оригиналы на английском. Уровень условный, язык классики может быть сложнее. Читай по одной части и ставь закладку.':
        shelf==='feature'?'Истории на 700–900 слов. После текста — словарь, три вопроса и тема для письменного ответа.':
        'Короткие истории с переводом по абзацам. После проверки ответов появится отметка о прочтении.'}</p>
    <div className="r-search"><Search size={18}/><input aria-label="Поиск в библиотеке" placeholder="Название или тема" value={search}
      onChange={e=>{query(e.target.value);more(24)}}/></div>
    <div className="line r-controls">
      <select aria-label="Фильтр по теме" value={topic} onChange={e=>{filter(e.target.value);more(24)}}>{available.map(([k,v])=>
        <option value={k} key={k}>{v}</option>)}</select>
      <button aria-pressed={newOnly} onClick={()=>only(!newOnly)}>Не прочитано</button>
    </div>
    {shelf==='short'&&a.plan.anki&&a.recommendation&&!search&&!newOnly&&topic==='all'&&<button className="suggested-text" disabled={busy} onClick={()=>load({action:'open',key:a.recommendation?.key})}>
      <span>{a.recommendation.title}<small>Слов из твоих карточек за месяц · {a.recommendation.count}</small></span><ChevronRight size={18}/></button>}
    <small role="status">Найдено · {count}</small>
    {shelf!=='book'?<>
      {!!items.length&&<div className="surface shelf">{items.slice(0,limit).map(s=>
        <button key={s.key} disabled={busy} onClick={()=>load({action:'open',key:s.key})}>
          <span lang="en">{s.title}<small lang="ru">{s.level?s.level+' · ':''}{a.topics[s.topic]}{s.words?' · '+wordCount(s.words)+' · '+Math.ceil(s.words/a.plan.speed)+' мин':''}{s.key===a.today?' · Сегодня':''}</small></span>
          {a.marked.includes(s.key)?<Bookmark aria-label="Закладка"/>:s.read?<Check aria-label="Прочитано"/>:<ChevronRight/>}</button>)}</div>}
      {items.length>limit&&<button className="primary" onClick={()=>more(limit+24)}>Ещё · {Math.min(24,items.length-limit)}</button>}
    </>:books.map(b=><div className="surface r-book" key={b.key}>
      <small>{b.level} · {a.topics[b.topic]}</small>
      <h3 lang="en">{b.title}</h3><small lang="en">{b.author}</small>
      <progress aria-label="Прочитано" max={b.total} value={b.read}/>
      <div className="line"><span>Прочитано · {b.read} из {b.total}</span>
        <button className="link" disabled={busy} onClick={()=>load({action:'open',key:'book_'+b.key+'_'+b.position})}>
          {b.position===1?'Начать':'К части '+b.position}<ChevronRight size={16}/></button></div>
    </div>)}
    {!count&&<p>Совпадений нет. Попробуй другую тему или убери фильтры.</p>}
  </>
}

export function Reading({initData,close}:{initData:string,close:()=>void}){
  const [article,show]=useState<TextDay>()
  const [mode,view]=useState<'text'|'list'|'filters'>('text')
  const [shelf,setShelf]=useState<Shelf>('catalog')
  const [filters,updateFilters]=useState(defaultBrowse)
  const [word,select]=useState<{part:number,word:string}>()
  const [marks,choose]=useState<number[]>([])
  const [error,fail]=useState('')
  const [busy,wait]=useState(false)
  const [translations,toggle]=useState<number[]>([])
  const [draft,write]=useState('')
  const [hints,highlight]=useState(false)
  const drafts=useRef(new Map<string,string>())
  const scroll=useRef(0)
  const lock=useRef(false)
  const sound=useSound()
  const popup=useRef<HTMLDialogElement>(null)
  function jump(i:number){document.getElementById('paragraph-'+i)?.scrollIntoView({block:'start'})}
  async function load(data?:Record<string,unknown>){
    if(lock.current)return
    lock.current=true;wait(true);fail('')
    try{
      const res=await fetchAgain('/api/reading',{method:data?'POST':'GET',
        headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'},
        body:data?JSON.stringify(data):undefined})
      const result=await res.json()
      learnVoices(result.voice)
      if(!res.ok)throw new Error(typeof result.detail==='string'?result.detail:'Открой текст ещё раз.')
      if(data?.action==='mark'&&article){
        const marked=article.marked.filter(k=>k!==article.key)
        if(result.paragraph>=0)marked.push(article.key)
        show({...article,mark:result.paragraph,marked,books:article.books.map(b=>b.key===article.book&&result.paragraph>=0?
          {...b,position:article.number||1}:b)})
        return
      }
      if(data?.action==='note'&&article){
        if(drafts.current.get(article.key)===data.note)drafts.current.delete(article.key)
        write(current=>current===data.note?result.note:current)
        show({...article,note:result.note});return
      }
      show(result)
      if(data?.action!=='save'&&data?.action!=='rate'){
        choose(result.answers??result.questions.map(()=>-1));view('text')
        if(data?.action!=='answer'){
          toggle([]);write(drafts.current.get(result.key)??result.note);highlight(result.kind==='short'||result.parts.some((p:Part)=>p.ru))
          window.scrollTo(0,0)
          if(result.mark>=0)requestAnimationFrame(()=>requestAnimationFrame(()=>jump(result.mark)))
        }
      }
    }catch(e){fail(e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Попробуй ещё раз.')}
    finally{wait(false);lock.current=false}
  }
  useEffect(()=>{void load()},[])
  useEffect(()=>hush,[article?.key])
  useEffect(()=>{if(word)popup.current?.showModal()},[word])
  const w=word&&article?.parts[word.part]?.words[word.word]
  function lookup(part:number,token:string){
    const key=plain(token)
    const info=article?.parts[part].words[key]
    if(!info||!hints)return <span>{token}</span>
    return <button className={'lookup'+(info.focus?' focus':'')+(info.seen?' familiar':'')}
      onClick={()=>select({part,word:key})}>{token}</button>
  }
  function open(next:typeof mode){
    if(mode==='text'&&next!=='text')scroll.current=window.scrollY
    view(next)
    requestAnimationFrame(()=>window.scrollTo(0,next==='text'?scroll.current:0))
  }
  const message=error&&<div className="message" role="alert">{error}<button disabled={busy} onClick={()=>{select(undefined);void load()}}>Обновить</button></div>
  const submitted=article?.answers!=null
  const b=article?.books.find(x=>x.key===article.book)
  const openShelf=(tab:Shelf)=>{setShelf(tab);open('list')}
  const source=article?.source
  const part=(number:number)=>load({action:'open',key:'book_'+b?.key+'_'+number})
  return <div className="reading">
    <header>
      <button aria-label="Назад" className="icon" disabled={busy} onClick={()=>mode==='text'?close():open('text')}><ArrowLeft/></button>
      <div className="title"><h1>{mode==='list'?'Библиотека':mode==='filters'?'Настройки чтения':'Чтение'}</h1>
        {article&&<small>{mode==='filters'?'Твой уровень · '+article.level:
          numberText(article.count)+' текстов · '+article.books.length+' книг'}</small>}</div>
      {mode==='text'&&article&&<>
        <button className="icon" disabled={busy} aria-label="Библиотека текстов" onClick={()=>openShelf('catalog')}><LibraryBig/></button>
        <button className="icon" disabled={busy} aria-label="Уровень и интересы" onClick={()=>open('filters')}><SlidersHorizontal/></button>
      </>}
    </header>
    {!word&&message}
    {!article&&busy&&<p>Загружаем текст…</p>}
    {article&&mode==='list'&&<>
      <div className="r-tabs" role="group" aria-label="Раздел библиотеки">
        {(Object.keys(modes) as Shelf[]).map(key=><button key={key} aria-pressed={key===shelf}
          onClick={()=>openShelf(key)}>
          {modes[key]}<small>{numberText(key==='catalog'?article.count:key==='short'?article.library.length:
            key==='book'?article.books.length:article.features.length)}</small>
        </button>)}
      </div>
      {shelf==='catalog'?
        <Catalog a={article} busy={busy} load={load} initData={initData} filters={filters} update={updateFilters}/>:
        <ShelfList key={shelf} a={article} shelf={shelf} load={load} busy={busy}/>}
    </>}
    {article&&mode==='filters'&&<ReaderPlan a={article} busy={busy} load={load}/>}
    {article&&mode==='text'&&<>
      <button className="rp-welcome" disabled={busy} onClick={()=>open('filters')}>
        <SlidersHorizontal size={19}/>
        <span>Настроить план чтения
          <small>{article.mode==='personal'?
            [lengthLabel(article.plan.length),article.plan.anki?'Слова из Anki':''].filter(Boolean).join(' · '):
            'Выбери длину, сложность и интересы'}</small>
        </span><ChevronRight size={18}/>
      </button>
      <div className="r-nav">
        <button disabled={busy} onClick={()=>openShelf('catalog')} aria-pressed={article.kind==='article'}><LibraryBig/>Все тексты</button>
        <button disabled={busy} onClick={()=>openShelf('short')} aria-pressed={article.kind==='short'}><BookMarked/>Рассказы</button>
        <button disabled={busy} onClick={()=>openShelf('feature')} aria-pressed={article.kind==='feature'}><Newspaper/>Выпуски</button>
        {!!article.books.length&&<button disabled={busy} onClick={()=>openShelf('book')} aria-pressed={article.kind==='book'}><BookOpen/>Книги</button>}
      </div>
      <CurrentLevel a={article} busy={busy} load={load}/>
      <section className="surface story" key={article.key}>
        <div className="line"><span className="reading-level">{article.difficulty?'Текст · '+article.difficulty+' · ':''}{article.topics[article.section]}</span>
          {article.today===article.key?<small>Текст дня</small>:<button onClick={()=>load()} className="link">К тексту дня</button>}</div>
        <h2 lang="en">{article.title}</h2>
        <small className="rp-meta">{[b?.author,article.genres[article.genre],wordCount(article.totalWords),
          Math.max(1,Math.ceil(article.totalWords/article.plan.speed))+' мин'].filter(Boolean).join(' · ')}</small>
        {article.mode==='personal'&&<div className="rp-match">
          <Matching fit={article.fit} matches={article.matches} weak={article.weak}/>
        </div>}
        {b&&<div className="line r-turn">
          <button className="link" disabled={busy||article.number===1} onClick={()=>part(article.number!-1)}>Назад</button>
          <select aria-label="Часть книги" value={article.number} onChange={e=>part(Number(e.target.value))}>
            {Array.from({length:b.total},(_,i)=><option key={i} value={i+1}>Часть {i+1} из {b.total}</option>)}
          </select>
          <button className="link" disabled={busy||article.number===b.total} onClick={()=>part(article.number!+1)}>Дальше</button>
        </div>}
        {article.kind==='short'?<p>Нажми на подчёркнутое слово, чтобы увидеть перевод и сохранить его. Зелёным отмечены знакомые слова.</p>:
          <div className="r-options">
            <button className="link" onClick={()=>highlight(!hints)}>{hints?'Скрыть подсказки':'Подсветить слова'}</button>
            {article.mark>=0&&<button className="link" onClick={()=>jump(article.mark)}>К закладке</button>}
            <small>{hints?'Нажми на подчёркнутое слово или фразу, чтобы увидеть перевод. ':''}Чтобы продолжить с нужного абзаца, нажми на закладку рядом с ним.{b?' Это оригинал книги. Уровень приблизительный.':''}</small>
          </div>}
        <div className="speak-pair"><SpeakAll texts={article.parts.map(p=>p.en)}>Слушать текст</SpeakAll>
          <SpeakAll texts={article.parts.map(p=>p.en)} slow>Медленно</SpeakAll></div>
        {article.parts.map((p,i)=><div key={i} className={'passage'+(article.mark===i?' r-marked':'')+(sound&&sound.src===recording(p.en)?' r-heard':'')} id={'paragraph-'+i}>
          {p.chapter&&<small className="r-chapter">Глава {p.chapter}</small>}
          {article.kind!=='short'&&<button className="r-mark" disabled={busy} aria-pressed={article.mark===i}
            onClick={()=>load({action:'mark',paragraph:article.mark===i?-1:i,key:article.key,level:article.level})}
            aria-label={'Закладка у абзаца '+(i+1)}><Bookmark size={16} fill={article.mark===i?'currentColor':'none'}/></button>}
          <div lang="en">{hints?pieces(p).map((token,j)=>
            <span key={j}>{j%2?lookup(i,token):token}</span>):p.en}</div>
          <div className="r-tools">{p.ru&&<button className="link" aria-expanded={translations.includes(i)}
            onClick={()=>toggle(old=>old.includes(i)?old.filter(t=>t!==i):[...old,i])}>
            <Languages size={16}/>{translations.includes(i)?'Скрыть перевод':'Перевод абзаца'}</button>}
            <Speak text={p.en} label="Послушать абзац" slow/><Speak text={p.en} label="Послушать абзац"/></div>
          {translations.includes(i)&&<p>{p.ru}</p>}
        </div>)}
        {source&&<p className="rp-source">
          Источник · {source.url?<a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>:source.title}
          {source.notice&&<span>{source.notice}</span>}
          {source.licenseUrl?<a href={source.licenseUrl} target="_blank" rel="noreferrer">
            {source.license||'Условия лицензии'}</a>:source.license&&<span>{source.license}</span>}
        </p>}
        {b&&!source&&<p>Оригинал из <a href={b.url} target="_blank" rel="noreferrer">Standard Ebooks</a></p>}
        {article.mark>=0&&<p role="status">Закладка сохранена · абзац {article.mark+1}</p>}
      </section>
      {!!Object.keys(article.glossary).length&&<details className="surface r-gloss">
        <summary>{article.kind==='feature'?'Словарь выпуска':'Слова из текста'} · {Object.keys(article.glossary).length}</summary>
        {Object.entries(article.glossary).map(([key,v])=>
          <button key={key} onClick={()=>select({word:key,part:article.parts.findIndex(p=>p.words[key])})}>
            <b lang="en">{key}</b><span>{v}</span></button>)}
      </details>}
      <div className="surface comprehension">
        <h2>Проверь себя</h2>
        {submitted&&<p role="status">Текст пройден. Верно {article.score} из {article.questions.length}.</p>}
        {article.questions.map((q,i)=><fieldset key={i}>
          <legend>{i+1}. {q.q}</legend>
          {q.options.map((o,j)=><button key={j} disabled={busy||submitted} aria-pressed={marks[i]===j}
            className={q.correct===j?'good':submitted&&marks[i]===j?'bad':''}
            onClick={()=>choose(m=>m.map((a,k)=>i===k?j:a))}>
            {q.correct===j?<Check size={17}/>:submitted&&marks[i]===j?<X size={17}/>:<span>{'АБВ'[j]}</span>}{o}
          </button>)}
          {submitted&&<p>{q.why}</p>}
        </fieldset>)}
        {submitted&&<Rate a={article} busy={busy} load={load}/>}
        {!submitted?<button className="primary" disabled={busy||marks.includes(-1)}
          onClick={()=>load({action:'answer',answers:marks,key:article.key,level:article.level})}>Проверить ответы</button>:
          <button className="primary" onClick={close}>Готово</button>}
      </div>
      {article.open&&<section className="surface r-writing"><h3>Своими словами</h3>
        <p lang="en">{article.open}</p><textarea value={draft} maxLength={1500} lang="en"
          aria-label="Письменный ответ" placeholder="Напиши ответ по-английски" rows={4}
          onChange={e=>{drafts.current.set(article.key,e.target.value);write(e.target.value)}}/>
        <small>Личная заметка без оценки. Друзья её не видят.</small>
        <button disabled={busy||draft===article.note} className="link" onClick={()=>load({action:'note',note:draft,key:article.key,level:article.level})}>
          {article.note&&draft===article.note?'Ответ сохранён':'Сохранить ответ'}</button>
      </section>}
      {b&&(article.number||0)<b.total&&<button className="primary" disabled={busy} onClick={()=>part(article.number!+1)}>Следующая часть</button>}
      <Recommendations key={'recommendations-'+article.key} a={article} busy={busy} load={load}/>
      <button className="link library-link" onClick={()=>openShelf(shelf)}><BookMarked size={17}/>
        {shelf==='catalog'?'Библиотека · '+numberText(article.count):
          shelf==='short'?'Другие рассказы':shelf==='feature'?'Другие выпуски':'Все книги'}
      </button>
    </>}
    {article&&word&&w&&<dialog ref={popup} onCancel={()=>select(undefined)}
      onClick={e=>{if(e.target===popup.current)select(undefined)}}>
      <div className="sheet">
        <div className="line"><h2 lang="en">{word.word}</h2><button aria-label="Закрыть" onClick={()=>select(undefined)}><X/></button></div>
        {message}
        {w.base&&<small>Форма слова <b lang="en">{w.base}</b></small>}
        <p>{w.meaning}</p>
        {w.other&&<p className="r-other">Или форма слова <b lang="en">{w.other.word}</b>: {w.other.meaning}</p>}
        <button className="primary" disabled={busy||w.saved} onClick={()=>load({action:'save',key:article.key,level:article.level,...word})}>
          {w.saved?<Check size={18}/>:<Bookmark size={18}/>}{w.saved?'В наборе «'+article.savedName+'»':'Сохранить в «'+article.savedName+'»'}</button>
      </div>
    </dialog>}
  </div>
}
