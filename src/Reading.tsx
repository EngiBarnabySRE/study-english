import {useEffect, useRef, useState} from 'react'
import {ArrowLeft,BookMarked,Bookmark,Check,ChevronRight,Languages,LibraryBig,SlidersHorizontal,X} from 'lucide-react'
import './reading.css'

type Word={focus:boolean,meaning:string,saved:boolean,seen:boolean}
type Part={en:string,ru:string,words:Record<string,Word>}
type TextDay={
  recommendation:{key:string,title:string,count:number}|null,
  title:string,key:string,level:string,section:string,today:string,topic:string,topics:Record<string,string>,
  parts:Part[],library:{topic:string,title:string,key:string,read:boolean}[],savedName:string,
  questions:{q:string,options:string[],correct?:number,why?:string}[],score:number|null,answers:number[]|null
}
export function Reading({initData,close}:{initData:string,close:()=>void}){
  const [article,show]=useState<TextDay>()
  const [mode,view]=useState<'text'|'list'|'filters'>('text')
  const [word,select]=useState<{part:number,word:string}>()
  const [marks,choose]=useState<number[]>([-1,-1])
  const [error,fail]=useState('')
  const [busy,wait]=useState(false)
  const [translations,toggle]=useState<number[]>([])
  const lock=useRef(false)
  const popup=useRef<HTMLDialogElement>(null)
  async function load(data?:Record<string,unknown>){
    if(lock.current)return
    lock.current=true;wait(true);fail('')
    try{
      const res=await fetch('/api/reading',{method:data?'POST':'GET',
        headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'},
        body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(20000)})
      const result=await res.json()
      if(!res.ok)throw new Error(typeof result.detail==='string'?result.detail:'Открой текст ещё раз.')
      show(result)
      if(data?.action!=='save'){
        choose(result.answers??[-1,-1]);view('text')
        if(data?.action!=='answer'){toggle([]);window.scrollTo(0,0)}
      }
    }catch(e){fail(e instanceof Error&&e.name==='Error'?e.message:'Проверь подключение.')}
    finally{wait(false);lock.current=false}
  }
  useEffect(()=>{void load()},[])
  useEffect(()=>{if(word)popup.current?.showModal()},[word])
  const w=word&&article?.parts[word.part].words[word.word]
  function lookup(part:number,token:string){
    const key=token.toLowerCase().replaceAll('’',"'")
    const info=article?.parts[part].words[key]
    if(!info)return <span>{token}</span>
    return <button className={'lookup'+(info.focus?' focus':'')+(info.seen?' familiar':'')}
      onClick={()=>select({part,word:key})}>{token}</button>
  }
  function open(next:typeof mode){view(next);window.scrollTo(0,0)}
  const message=error&&<div className="message" role="alert">{error}<button disabled={busy} onClick={()=>{select(undefined);void load()}}>Обновить</button></div>
  const submitted=article?.answers!=null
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
    {article&&mode==='list'&&<>
      <p>Выбери рассказ. Отметка появится после ответов на оба вопроса на уровне {article.level}.</p>
      {article.recommendation&&<button className="suggested-text" disabled={busy} onClick={()=>load({action:'open',key:article.recommendation?.key})}>
        <span>{article.recommendation.title}<small>Слов из твоих карточек за месяц · {article.recommendation.count}</small></span>
        <ChevronRight size={18}/></button>}
      <div className="surface shelf">{article.library.map(s=>
        <button key={s.key} disabled={busy} onClick={()=>load({action:'open',key:s.key})}>
          <span lang="en">{s.title}<small lang="ru">{article.topics[s.topic]}{s.key===article.today?' · Сегодня':''}</small></span>
          {s.read?<Check aria-label="Прочитано"/>:<ChevronRight/>}
        </button>)}</div>
    </>}
    {article&&mode==='filters'&&<form className="surface reader-settings" onSubmit={e=>{
      e.preventDefault()
      void load({action:'settings',...Object.fromEntries(new FormData(e.currentTarget))})
    }}>
      <label>Уровень текста<select name="level" defaultValue={article.level}>
        {['A1','A2','B1','B2'].map(l=><option key={l}>{l}</option>)}
      </select></label>
      <p>С каждым уровнем в рассказе больше подробностей и сложнее конструкции. Набор для карточек останется прежним.</p>
      <label>Тема дня<select name="topic" defaultValue={article.topic}>
        {Object.entries(article.topics).map(([key,label])=><option key={key} value={key}>{label}</option>)}
      </select></label>
      <p>Каждый день выбираем следующий рассказ из библиотеки по твоей теме. Когда они закончатся, круг повторится.</p>
      <button className="primary" disabled={busy}>Применить</button>
    </form>}
    {article&&mode==='text'&&<>
      <section className="surface story">
        <div className="line"><span className="reading-level">{article.level} · {article.topics[article.section]}</span>
          {article.today===article.key?<small>Текст дня</small>:<button onClick={()=>load()} className="link">К тексту дня</button>}</div>
        <h2 lang="en">{article.title}</h2>
        <p>Нажми на слово с подчёркиванием, чтобы увидеть перевод и сохранить его. Зелёным отмечены знакомые по карточкам слова.</p>
        {article.parts.map((p,i)=><div key={i} className="passage">
          <div lang="en">{p.en.split(/([A-Za-z]+(?:['’][A-Za-z]+)*)/g).map((token,j)=>
            <span key={j}>{j%2?lookup(i,token):token}</span>)}</div>
          <button className="link" aria-expanded={translations.includes(i)}
            onClick={()=>toggle(old=>old.includes(i)?old.filter(t=>t!==i):[...old,i])}>
            <Languages size={16}/>{translations.includes(i)?'Скрыть перевод':'Перевод абзаца'}</button>
          {translations.includes(i)&&<p>{p.ru}</p>}
        </div>)}
      </section>
      <div className="surface comprehension">
        <h2>Проверь себя</h2>
        {submitted&&<p role="status">Текст пройден. Верно {article.score} из 2.</p>}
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
      <button className="link library-link" onClick={()=>open('list')}><BookMarked size={17}/>Другие рассказы</button>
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
