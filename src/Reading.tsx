import {useEffect, useRef, useState} from 'react'
import {ArrowLeft,BookMarked,Bookmark,Check,ChevronRight,Languages,LibraryBig,SlidersHorizontal,X,BookOpen,Newspaper,Search} from 'lucide-react'
import './reading.css'

type Word={focus:boolean,meaning:string,saved:boolean,seen:boolean}
type Part={en:string,ru:string,words:Record<string,Word>,chapter?:number}
type Shelf='short'|'feature'|'book'
type Item={topic:string,title:string,key:string,read:boolean,level?:string,words?:number}
type Edition={title:string,key:string,topic:string,level:string,total:number,position:number,author:string,read:number,url:string}
type TextDay={
  recommendation:{key:string,title:string,count:number}|null,
  title:string,key:string,level:string,section:string,today:string,topic:string,topics:Record<string,string>,
  parts:Part[],library:Item[],features:Item[],books:Edition[],savedName:string,
  questions:{q:string,options:string[],correct?:number,why?:string}[],score:number|null,answers:number[]|null,
  mode:Shelf|'auto',pinned:string,kind:Shelf,difficulty?:string,book?:string,number?:number,
  totalWords:number,mark:number,marked:string[],note:string,open?:string,glossary:Record<string,string>
}
const modes={short:'Рассказы',feature:'Выпуски',book:'Книги'}
function ShelfList({a,shelf,setShelf,load,busy}:{a:TextDay,shelf:Shelf,setShelf:(s:Shelf)=>void,load:(d:Record<string,unknown>)=>void,busy:boolean}){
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
    <div className="r-tabs">{(Object.keys(modes) as Shelf[]).map(k=>
      <button key={k} aria-pressed={k===shelf} onClick={()=>{setShelf(k);filter('all');query('');more(24)}}>
        {modes[k]}<small>{(k==='short'?a.library:k==='book'?a.books:a.features).length}</small>
      </button>)}</div>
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
    {shelf==='short'&&a.recommendation&&!search&&!newOnly&&topic==='all'&&<button className="suggested-text" disabled={busy} onClick={()=>load({action:'open',key:a.recommendation?.key})}>
      <span>{a.recommendation.title}<small>Слов из твоих карточек за месяц · {a.recommendation.count}</small></span><ChevronRight size={18}/></button>}
    <small role="status">Найдено · {count}</small>
    {shelf!=='book'?<>
      {!!items.length&&<div className="surface shelf">{items.slice(0,limit).map(s=>
        <button key={s.key} disabled={busy} onClick={()=>load({action:'open',key:s.key})}>
          <span lang="en">{s.title}<small lang="ru">{s.level?s.level+' · ':''}{a.topics[s.topic]}{s.words?' · '+s.words+' слов':''}{s.key===a.today?' · Сегодня':''}</small></span>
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
  const [shelf,setShelf]=useState<Shelf>('short')
  const [word,select]=useState<{part:number,word:string}>()
  const [marks,choose]=useState<number[]>([])
  const [error,fail]=useState('')
  const [busy,wait]=useState(false)
  const [translations,toggle]=useState<number[]>([])
  const [draft,write]=useState('')
  const [format,chooseFormat]=useState<string>('auto')
  const [hints,highlight]=useState(false)
  const lock=useRef(false)
  const popup=useRef<HTMLDialogElement>(null)
  function jump(i:number){document.getElementById('paragraph-'+i)?.scrollIntoView({block:'start'})}
  async function load(data?:Record<string,unknown>){
    if(lock.current)return
    lock.current=true;wait(true);fail('')
    try{
      const res=await fetch('/api/reading',{method:data?'POST':'GET',
        headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'},
        body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(25000)})
      const result=await res.json()
      if(!res.ok)throw new Error(typeof result.detail==='string'?result.detail:'Открой текст ещё раз.')
      if(data?.action==='mark'&&article){
        const marked=article.marked.filter(k=>k!==article.key)
        if(result.paragraph>=0)marked.push(article.key)
        show({...article,mark:result.paragraph,marked,books:article.books.map(b=>b.key===article.book&&result.paragraph>=0?
          {...b,position:article.number||1}:b)})
        return
      }
      if(data?.action==='note'&&article){write(result.note);show({...article,note:result.note});return}
      show(result)
      if(data?.action!=='save'){
        choose(result.answers??result.questions.map(()=>-1));view('text')
        if(data?.action!=='answer'){
          toggle([]);write(result.note);highlight(result.kind==='short');chooseFormat(result.mode)
          setShelf(result.kind);window.scrollTo(0,0)
          if(result.mark>=0)requestAnimationFrame(()=>requestAnimationFrame(()=>jump(result.mark)))
        }
      }
    }catch(e){fail(e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Попробуй ещё раз.')}
    finally{wait(false);lock.current=false}
  }
  useEffect(()=>{void load()},[])
  useEffect(()=>{if(word)popup.current?.showModal()},[word])
  const w=word&&article?.parts[word.part].words[word.word]
  function lookup(part:number,token:string){
    const key=token.toLowerCase().replaceAll('’',"'")
    const info=article?.parts[part].words[key]
    if(!info||!hints)return <span>{token}</span>
    return <button className={'lookup'+(info.focus?' focus':'')+(info.seen?' familiar':'')}
      onClick={()=>select({part,word:key})}>{token}</button>
  }
  function open(next:typeof mode){view(next);window.scrollTo(0,0)}
  const message=error&&<div className="message" role="alert">{error}<button disabled={busy} onClick={()=>{select(undefined);void load()}}>Обновить</button></div>
  const submitted=article?.answers!=null
  const b=article?.books.find(x=>x.key===article.book)
  const openShelf=(tab:Shelf)=>{setShelf(tab);open('list')}
  const part=(number:number)=>load({action:'open',key:'book_'+b?.key+'_'+number})
  return <div className="reading">
    <header>
      <button aria-label="Назад" className="icon" disabled={busy} onClick={()=>mode==='text'?close():open('text')}><ArrowLeft/></button>
      <div className="title"><h1>{mode==='list'?'Библиотека':mode==='filters'?'Настройки чтения':'Чтение'}</h1>
        <small>{article?.level} · {article?.topics[article.topic]}</small></div>
      {mode==='text'&&article&&<>
        <button className="icon" aria-label="Библиотека текстов" onClick={()=>open('list')}><LibraryBig/></button>
        <button className="icon" aria-label="Уровень и интересы" onClick={()=>open('filters')}><SlidersHorizontal/></button>
      </>}
    </header>
    {!word&&message}
    {!article&&busy&&<p>Загружаем текст…</p>}
    {article&&mode==='list'&&<ShelfList a={article} shelf={shelf} setShelf={setShelf} load={load} busy={busy}/>}
    {article&&mode==='filters'&&<form className="surface reader-settings" onSubmit={e=>{
      e.preventDefault()
      void load({action:'settings',...Object.fromEntries(new FormData(e.currentTarget))})
    }}>
      <label>Уровень текста<select name="level" defaultValue={article.level}>
        {['A1','A2','B1','B2'].map(l=><option key={l}>{l}</option>)}
      </select></label>
      <label>План чтения<select name="kind" value={format} onChange={e=>chooseFormat(e.target.value)}>
        <option value="auto">По уровню</option>
        <option value="short">Короткий рассказ</option>
        <option value="feature">Большой выпуск</option>
        {!!article.books.length&&<option value="book">Читать книгу по частям</option>}
      </select></label>
      {format==='book'?<>
        <input type="hidden" name="topic" value={article.topic}/>
        <label>Книга<select name="book" defaultValue={article.pinned||article.book||article.books[0]?.key}>
          {article.books.map(b=><option key={b.key} value={b.key}>{b.title}</option>)}
        </select></label>
        <p>Начнём с закладки. После ответов на вопросы в плане появится следующая часть.</p>
      </>:<>
        <label>Тема дня<select name="topic" defaultValue={article.topic}>
          {Object.entries(article.topics).map(([key,label])=><option key={key} value={key}>{label}</option>)}
        </select></label>
        <p>В режиме «По уровню» на A1 и A2 открываются короткие истории. На B1 и B2 сначала идут непрочитанные выпуски, затем {article.books.length?'книги при выборе всех тем или ':''}короткие рассказы по выбранной теме.</p>
        <p>В библиотеке {article.library.length} коротких историй и {article.features.length} больших выпусков, по одному на тему. Выбери «Все темы» для ежедневного чередования.</p>
      </>}
      <button className="primary" disabled={busy}>Применить</button>
    </form>}
    {article&&mode==='text'&&<>
      <div className="r-nav">
        <button onClick={()=>openShelf('short')} aria-pressed={article.kind==='short'}><BookMarked/>Рассказы</button>
        <button onClick={()=>openShelf('feature')} aria-pressed={article.kind==='feature'}><Newspaper/>Выпуски</button>
        {!!article.books.length&&<button onClick={()=>openShelf('book')} aria-pressed={article.kind==='book'}><BookOpen/>Книги</button>}
      </div>
      <section className="surface story">
        <div className="line"><span className="reading-level">{article.difficulty||article.level} · {article.topics[article.section]}</span>
          {article.today===article.key?<small>Текст дня</small>:<button onClick={()=>load()} className="link">К тексту дня</button>}</div>
        <h2 lang="en">{article.title}</h2>
        <small>{b&&b.author+' · '}{article.totalWords} слов</small>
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
            <small>Чтобы продолжить с нужного абзаца, нажми на закладку рядом с ним.{b?' Это оригинал книги. Уровень приблизительный.':''}</small>
          </div>}
        {article.parts.map((p,i)=><div key={i} className={'passage'+(article.mark===i?' r-marked':'')} id={'paragraph-'+i}>
          {p.chapter&&<small className="r-chapter">Глава {p.chapter}</small>}
          {article.kind!=='short'&&<button className="r-mark" disabled={busy} aria-pressed={article.mark===i}
            onClick={()=>load({action:'mark',paragraph:article.mark===i?-1:i,key:article.key,level:article.level})}
            aria-label={'Закладка у абзаца '+(i+1)}><Bookmark size={16} fill={article.mark===i?'currentColor':'none'}/></button>}
          <div lang="en">{hints?p.en.split(/([A-Za-z]+(?:['’][A-Za-z]+)*)/g).map((token,j)=>
            <span key={j}>{j%2?lookup(i,token):token}</span>):p.en}</div>
          {p.ru&&<button className="link" aria-expanded={translations.includes(i)}
            onClick={()=>toggle(old=>old.includes(i)?old.filter(t=>t!==i):[...old,i])}>
            <Languages size={16}/>{translations.includes(i)?'Скрыть перевод':'Перевод абзаца'}</button>}
          {translations.includes(i)&&<p>{p.ru}</p>}
        </div>)}
        {b&&<p>Оригинал из <a href={b.url} target="_blank" rel="noreferrer">Standard Ebooks</a></p>}
        {article.mark>=0&&<p role="status">Закладка сохранена · абзац {article.mark+1}</p>}
      </section>
      {!!Object.keys(article.glossary).length&&<details className="surface r-gloss">
        <summary>Словарь выпуска · {Object.keys(article.glossary).length}</summary>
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
        {!submitted?<button className="primary" disabled={busy||marks.includes(-1)}
          onClick={()=>load({action:'answer',answers:marks,key:article.key,level:article.level})}>Проверить ответы</button>:
          <button className="primary" onClick={close}>Готово</button>}
      </div>
      {article.open&&<section className="surface r-writing"><h3>Своими словами</h3>
        <p lang="en">{article.open}</p><textarea value={draft} maxLength={1500} lang="en"
          aria-label="Письменный ответ" placeholder="Напиши ответ по-английски" rows={4} onChange={e=>write(e.target.value)}/>
        <small>Личная заметка без оценки. Друзья её не видят.</small>
        <button disabled={busy||draft===article.note} className="link" onClick={()=>load({action:'note',note:draft,key:article.key,level:article.level})}>
          {article.note&&draft===article.note?'Ответ сохранён':'Сохранить ответ'}</button>
      </section>}
      {b&&(article.number||0)<b.total&&<button className="primary" disabled={busy} onClick={()=>part(article.number!+1)}>Следующая часть</button>}
      <button className="link library-link" onClick={()=>open('list')}><BookMarked size={17}/>{article.kind==='short'?'Другие рассказы':'Библиотека'}</button>
    </>}
    {article&&word&&w&&<dialog ref={popup} onCancel={()=>select(undefined)}
      onClick={e=>{if(e.target===popup.current)select(undefined)}}>
      <div className="sheet">
        <div className="line"><h2 lang="en">{word.word}</h2><button aria-label="Закрыть" onClick={()=>select(undefined)}><X/></button></div>
        {message}
        <p>{w.meaning}</p>
        <button className="primary" disabled={busy||w.saved} onClick={()=>load({action:'save',key:article.key,level:article.level,...word})}>
          {w.saved?<Check size={18}/>:<Bookmark size={18}/>}{w.saved?'В наборе «'+article.savedName+'»':'Сохранить в «'+article.savedName+'»'}</button>
      </div>
    </dialog>}
  </div>
}
