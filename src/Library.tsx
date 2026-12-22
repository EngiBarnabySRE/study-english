import {useEffect, useRef, useState, type ReactNode} from 'react'
import {ArrowLeft, Bookmark, Check, ChevronRight, CircleCheck, Layers, Pencil, Plus, Search, Trash2, X} from 'lucide-react'
import type {Snapshot} from './main'
import {SpeakPair, useAutoSpeech} from './Speak'
import './library.css'
import { fetchAgain } from './net'

const sections = [
  ['levels','Уровни'], ['goals','Цели'], ['situations','Ситуации'],
  ['topics','Темы'], ['phrases','Разговорные фразы'], ['phrasal','Фразовые глаголы']
] as const
type Category = typeof sections[number][0]
type SetInfo = {key:string, name:string, count:number, mine:boolean, icon:string|null, seen:number, known:number, section:'all'|'mine'|'levels_all'|Category}
type Result = {id:number, word:string, front:string, meaning:string, icon:string|null, mine:string[], known:boolean, level:'A1'|'A2'|'B1'|'B2'|'C1'|'C2'|null}
type Page = {active:string, groups:SetInfo[], total:number, results:Result[]}
type Info = {id:number, audio:string|null, wordAudio:string|null, front:string, back:string, icon:string|null, known:boolean}
type Operation = {action:'create'|'membership'|'study'|'rename'|'delete', key?:string, name?:string, cid?:number, enabled?:boolean}
type Props = {
  state:Snapshot, initData:string, focus:boolean, quick:boolean, known?:boolean, current?:number, close:()=>void,
  update:(s:Snapshot, study:boolean)=>void
}

const plural = new Intl.PluralRules('ru')
export function cardCount(n:number) {
  const form = plural.select(n)
  return n.toLocaleString('ru')+' '+(form==='one'?'карточка':form==='few'?'карточки':'карточек')
}

function groupStats(g:SetInfo) {
  return 'Начато '+g.seen+' из '+g.count+(g.known?' · Уже знаю '+g.known:'')
}

export function Drawing({id,size=44}:{id?:string|null,size?:number}) {
  if (!id) return null
  return <img className="drawing" loading="lazy" width={size} height={size} src={'/pictures/'+id+'.svg'} alt=""/>
}

function Sheet({children,close}:{children:ReactNode,close:()=>void}){
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(()=>{
    const node=ref.current!
    node.showModal()
    return ()=>node.close()
  },[])
  return <dialog ref={ref} onCancel={close} onClick={e=>{if(e.target===ref.current)close()}}>
    <div className="sheet">{children}</div>
  </dialog>
}

export function Library({state, initData, focus, quick, known, current, close, update}:Props){
  const [key,select] = useState(known?'known':'all')
  const [search,query] = useState('')
  const [inMain,openMain] = useState(false)
  const [globalList,showGlobal] = useState(focus)
  const [adding,pick] = useState(false)
  const [page,setPage] = useState<Page>()
  const [refresh,refreshPage] = useState(0)
  const [error,report] = useState('')
  const [loading,setLoading]=useState(true)
  const [busy,setBusy]=useState(false)
  const [detail,show]=useState<Info>()
  const [chosen,choose]=useState<number|undefined>(current)
  const [editor,edit]=useState<'create'|'rename'|'delete'|'save'|null>(current?'save':null)
  const [name,rename]=useState('')
  const [message,notify]=useState('')
  const [category,setCategory]=useState<Category>()
  const [withPhrases,setWithPhrases]=useState(state.active.startsWith('mix_'))
  useAutoSpeech(detail?.audio ?? detail?.wordAudio, detail?.id)
  const searchRef=useRef<HTMLInputElement>(null)
  const generation=useRef(0)
  const lock=useRef(false)
  const knownList=key==='known'
  const group = page?.groups.find(g=>g.key===key)
  const mine=page?.groups.filter(g=>g.mine)??[]
  const levels=page?.groups.filter(g=>g.section==='levels')??[]
  const mixedLevels=page?.groups.filter(g=>g.section==='levels_all')??[]
  const mixed=mixedLevels.length>0&&(withPhrases||!levels.length)
  const available=sections.map(([id,label])=>({id,label,items:id==='levels'?
    (mixed?mixedLevels:levels):page?.groups.filter(g=>g.section===id)??[]}))
    .filter(section=>section.items.length)
  const activeSection=page?.groups.find(g=>g.key===state.active)?.section
  const selectedCategory=available.find(s=>s.id===(category??(activeSection==='levels_all'?'levels':activeSection)))??available[0]
  const ready=selectedCategory?.items??[]
  const overview=key==='all'&&!inMain&&!globalList&&!search
  const requestKey=adding||(key==='all'&&!inMain)?'catalog':key
  const phrasal=page?.groups.find(g=>g.key==='phrasal_all')
  const selected=page?.results.find(c=>c.id===chosen)
  const headers={'X-Telegram-Init-Data':initData,'Content-Type':'application/json'}

  async function request(path:string,body?:unknown){
    const res=await fetchAgain('/api/'+path,{
      method:body?'POST':'GET', headers, body:body?JSON.stringify(body):undefined,
      signal:AbortSignal.timeout(30000)
    })
    const json=await res.json()
    if(!res.ok) throw new Error(typeof json.detail==='string'?json.detail:'Проверь данные и попробуй снова.')
    return json
  }
  const problem=(e:unknown)=>e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Попробуй ещё раз.'
  useEffect(()=>{
    const serial=++generation.current
    setLoading(true)
    const delay=window.setTimeout(async()=>{
      try{
        const p:Page=await request('library?'+new URLSearchParams({key:requestKey,q:search}))
        if(serial!==generation.current)return
        setPage(p)
        report('')
      }catch(e){if(serial===generation.current)report(problem(e))}
      finally{if(serial===generation.current)setLoading(false)}
    },search?170:0)
    return ()=>{clearTimeout(delay);generation.current++}
  },[search,requestKey,refresh])
  useEffect(()=>{if(focus)searchRef.current?.focus()},[])
  function navigate(to:string,showWords=false,add=false){
    report('');notify('');query('');pick(add);select(to);openMain(to==='all'&&showWords);showGlobal(false);show(undefined)
    window.scrollTo(0,0)
  }
  async function more(){
    if(!page||busy)return
    const serial=generation.current
    setBusy(true)
    try{
      const next:Page=await request('library?'+new URLSearchParams({key:requestKey,q:search,offset:String(page.results.length)}))
      if(serial===generation.current)setPage({...next,results:[...page.results,...next.results]})
    }catch(e){report(problem(e))}
    finally{setBusy(false)}
  }
  async function detailOf(id:number){
    report('')
    try{show(await request('library/'+id))}catch(e){report(problem(e))}
  }
  async function restore(id:number){
    if(lock.current)return
    lock.current=true; setBusy(true); report('');notify('')
    try{
      const next:Snapshot=await request('vocabulary/restore',{version:state.version,cid:id})
      update(next,false)
      show(undefined)
      notify('Карточка снова среди новых.')
      refreshPage(x=>x+1)
      window.scrollTo(0,0)
    }catch(e){report(problem(e))}
    finally{setBusy(false);lock.current=false}
  }
  function finish(){
    edit(null);show(undefined);rename('');report('')
    if(current)close()
  }
  function save(id:number){
    choose(id);show(undefined);rename('');edit('save')
  }
  async function apply(op:Operation){
    if(lock.current)return
    lock.current=true; setBusy(true); report('');notify('')
    try{
      const result:{key:string,state:Snapshot}=await request('library',{...op,version:state.version})
      update(result.state,op.action==='study')
      if(op.action==='study')return
      if(op.action==='membership'&&adding&&page){
        const delta=op.enabled?1:-1
        setPage({...page,groups:page.groups.map(g=>g.key===op.key?{...g,count:g.count+delta}:g),
          results:page.results.map(c=>c.id===op.cid?{...c,mine:op.enabled?[...c.mine,key]:c.mine.filter(k=>k!==key)}:c)})
        return
      }
      finish()
      if(op.action==='create'&&!op.cid)navigate(result.key,true,true)
      if(op.action==='delete')navigate('all')
      if(op.action==='membership'||op.cid)notify(op.enabled===false?'Убрано из набора':'Добавлено в набор')
      refreshPage(x=>x+1)
    }catch(e){report(problem(e))}
    finally{setBusy(false);lock.current=false}
  }
  const fail=error&&<div className="message" role="alert">{error}<button onClick={close}>{quick?'Назад':'К карточкам'}</button></div>
  const title=editor==='rename'?'Название набора':editor==='delete'?'Удалить набор?':editor==='save'?'Сохранить в набор':'Новый набор'
  function groupRow(g:SetInfo){
    return <button key={g.key} className="group-row" disabled={busy} onClick={()=>openGroup(g)}>
      <span className="group-mark">{g.mine?<Bookmark size={19}/>:<Layers size={20}/>}</span>
      <span>{g.name}<small>{groupStats(g)}</small></span>
      {g.key===state.active&&<Check size={18}/>}<ChevronRight size={18}/>
    </button>
  }
  function openGroup(g:SetInfo){
    if(quick) void apply({action:'study',key:g.key})
    else navigate(g.key,true)
  }
  const catalog = ready.length>0 && <>
    {available.length>1 && <div className="categories" role="group" aria-label="Готовые наборы">
      {available.map(s=><button key={s.id} aria-pressed={selectedCategory===s} onClick={()=>setCategory(s.id)}>
        {s.label} <span>{s.items.length}</span>
      </button>)}
    </div>}
    {selectedCategory?.id==='levels'&&<>
      {levels.length>0&&mixedLevels.length>0&&<div className="level-mode" role="group" aria-label="Состав наборов по уровням">
        <button aria-pressed={!mixed} onClick={()=>setWithPhrases(false)}>Только слова</button>
        <button aria-pressed={mixed} onClick={()=>setWithPhrases(true)}>С выражениями</button>
      </div>}
      <p className="category-note" aria-live="polite">
        {mixed?'Включены фразовые глаголы и мини-диалоги.':'Здесь слова без фразовых глаголов и мини-диалогов.'}
        {' '}Уровень примерный и зависит от значения в примере.
      </p>
    </>}
    {selectedCategory?.id==='phrasal'&&<p className="category-note">Выбери все фразовые глаголы или одну тему. В основной колоде появятся только те, которые уже пора повторить.</p>}
    {selectedCategory?.id==='phrases'&&<p className="category-note">Прочитай диалог и вспомни смысл выделенной реплики. На обороте есть перевод и подсказка, когда так говорят.</p>}
    <div className="topic-grid">{ready.map(g=><button key={g.key} className="topic" disabled={busy} onClick={()=>openGroup(g)}>
        <span className="tile-art"><Drawing id={g.icon} size={46}/>{state.active===g.key&&<Check size={20}/>}</span>
        <span>{g.name}</span>
        <small>{quick&&!g.seen&&!g.known?cardCount(g.count):groupStats(g)}</small>
        {!quick&&<progress value={g.seen} max={g.count} aria-label={g.name}/>}
    </button>)}</div>
    {selectedCategory?.id==='levels'&&<p className="credits">Уровни определены по контексту с опорой на <a href="https://github.com/openlanguageprofiles/olp-en-cefrj" target="_blank" rel="noreferrer">CEFR-J 1.5</a> (A1–B2, Yukio Tono, TUFS) и <a href="https://github.com/openlanguageprofiles/olp-en-cefrj#terms-of-use" target="_blank" rel="noreferrer">Octanove Labs</a> (C1–C2, адаптация по <a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noreferrer">CC BY-SA 4.0</a>).</p>}
    <p className="credits">Иллюстрации <a href="https://github.com/jdecked/twemoji" target="_blank" rel="noreferrer">Twemoji</a> © Twitter и авторы Twemoji · <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a></p>
  </>
  if(quick){
    const personal = mine.filter(g=>g.count>0)
    return <div className="library picker" aria-busy={busy||loading}>
      {fail}
      {loading&&<p role="status">Загружаем наборы…</p>}
      {page && <>
        {ready.length||personal.length?<p>Нажми на набор, чтобы начать. Новые слова пойдут из него, а повторения — из всей колоды.</p>:
          <p>Здесь пока нет готовых наборов. Вернись назад и начни с основной колоды.</p>}
        {personal.length>0&&<><h2 className="lib-heading">Мои наборы</h2>
          <div className="surface group-rows">{personal.map(groupRow)}</div></>}
        {catalog}
      </>}
    </div>
  }
  return <div className="library">
    {!overview&&<div className="line library-nav">
      <button className="link" onClick={()=>adding?navigate(key,true):navigate('all')}><ArrowLeft size={18}/>{adding?'К набору':'Все наборы'}</button>
      {group?.mine&&!adding&&<div className="tools">
        <button aria-label="Переименовать" onClick={()=>{rename(group.name);edit('rename')}}><Pencil size={18}/></button>
        <button aria-label="Удалить набор" onClick={()=>edit('delete')}><Trash2 size={18}/></button></div>}
    </div>}
    {(key!=='all'||inMain)&&group&&<div className="collection-title">
      <Drawing id={group.icon} size={46}/>
      <div><h2>{group.name}</h2><p>{adding?'Выбирай карточки из всей колоды':groupStats(group)}</p></div>
    </div>}
    {knownList&&<>
      <div className="collection-title known-title">
        <span className="group-mark"><CircleCheck size={22}/></span>
        <div><h2>Уже знаю</h2><p>{cardCount(state.known_count)} без повторений</p></div>
      </div>
      {state.known_count>0&&<p className="category-note">Открой карточку, чтобы вернуть её в обучение.</p>}
    </>}
    {inMain&&<p className="category-note">Новые фразовые глаголы вынесены в отдельный набор. Повторения общие.</p>}
    {group&&(inMain||key!=='all')&&<div className="study-controls">
      {!adding&&<button className="primary" disabled={busy||!group.count} onClick={()=>apply({action:'study',key})}>
        {key==='all'?'Учить основную колоду':'Учить набор'}</button>}
      {group.mine&&<button className="secondary" disabled={busy} onClick={()=>{navigate(key,true,!adding);refreshPage(v=>v+1)}}>
        {adding?<Check size={17}/>:<Plus size={18}/>}{adding?'Готово · '+group.count:'Добавить слова'}</button>}
    </div>}
    <div className="find">
      <Search size={20}/><input type="search" ref={searchRef} maxLength={100} value={search}
        placeholder={knownList?'Поиск среди знакомых':requestKey==='catalog'?'Слово, перевод или пример':'Поиск в наборе'} aria-label="Поиск карточек"
        onChange={e=>{query(e.target.value);notify('')}}/>
      {search&&<button aria-label="Очистить" onClick={()=>{query('');searchRef.current?.focus()}}><X size={18}/></button>}
    </div>
    {!editor&&!detail&&fail}
    {message&&<div className="message" role="status">{message}<button aria-label="Скрыть сообщение" onClick={()=>notify('')}><X size={16}/></button></div>}
    {overview&&page&&<>
      <div className="surface group-rows">
        {groupRow(page.groups[0])}{phrasal&&groupRow(phrasal)}
        <button className="group-row known-row" disabled={busy} onClick={()=>navigate('known')}>
          <span className="group-mark"><CircleCheck size={21}/></span>
          <span>Уже знаю<small>{cardCount(state.known_count)} без повторений</small></span>
          <ChevronRight size={18}/>
        </button>
      </div>
      <div className="line lib-heading"><h2>Мои наборы</h2>
        <button className="link" onClick={()=>{choose(undefined);edit('create')}}><Plus size={18}/>Создать</button></div>
      {mine.length?<div className="surface group-rows">{mine.map(groupRow)}</div>:
        <p className="empty-mine">Собери свой набор из найденных слов или сохрани карточку во время занятия.</p>}
      <h2 className="ready-title">Готовые наборы</h2>
      <p>Выбирай новые слова из набора. Повторения останутся общими.</p>
      {catalog}
    </>}
    {!overview&&!loading&&page&&<>
      <div className="line lib-heading"><p>Найдено {page.total}</p>
       {key==='all'&&<button className="link" onClick={()=>{choose(undefined);edit('create')}}><Plus size={18}/>Новый набор</button>}</div>
      <div className="surface results">
        {!page.total&&<p className="empty">{search?'Попробуй другое слово или часть перевода.':
          knownList?'Нажми «Уже знаю» на новой карточке, и она появится здесь. Дневной лимит сохранится.':
          'Здесь пока нет слов. Нажми «Добавить слова».'}</p>}
        {page.results.map(card=><div key={card.id} className="result">
          <button className="preview" onClick={()=>detailOf(card.id)}>
            <span><b>{card.word}</b>{card.level&&<span className="level-mark" aria-label={'Уровень '+card.level}>{card.level}</span>}
              {card.known&&!knownList&&<span className="known-mark"><CircleCheck size={13}/>Уже знаю</span>}
              {' '}<span>{card.meaning}</span><small>{card.front}</small></span>
          </button>
          <button className={'tag '+(card.mine.length?'saved':'')} disabled={busy}
            aria-label={(adding&&card.mine.includes(key)?'Убрать ':'Сохранить ')+card.word}
            onClick={()=>adding?apply({action:'membership',key,cid:card.id,enabled:!card.mine.includes(key)}):save(card.id)}>
            {adding?(card.mine.includes(key)?<Check/>:<Plus/>):<Bookmark fill={card.mine.length?'currentColor':'none'} size={20}/>}
          </button>
        </div>)}
      </div>
      {page.results.length<page.total&&<button onClick={more} disabled={busy} className="link load-more">Показать ещё</button>}
    </>}
    {loading&&(!overview||!page)&&<p className="empty">Загружаем карточки…</p>}
    {detail&&<Sheet close={finish}>
      <div className="line"><b>{detail.known?'Уже знаю':'Карточка'}</b><button onClick={finish} aria-label="Закрыть"><X/></button></div>
      {fail}
      <div className="preview-question" lang="en" dangerouslySetInnerHTML={{__html:detail.front}}/>
      <SpeakPair src={detail.audio ?? detail.wordAudio}>{detail.audio ? 'Фраза' : 'Послушать'}</SpeakPair>
      <Drawing id={detail.icon} size={76}/>
      {detail.known&&<button className="primary restore-known" disabled={busy} onClick={()=>restore(detail.id)}>Вернуть в обучение</button>}
      <button className="secondary" disabled={busy} onClick={()=>save(detail.id)}><Bookmark size={18}/>В мой набор</button>
      <div className="explain" dangerouslySetInnerHTML={{__html:detail.back}}/>
    </Sheet>}
    {editor&&<Sheet close={finish}>
      <div className="line"><h2>{title}</h2><button onClick={finish} aria-label="Закрыть"><X/></button></div>
      {fail}
      {editor==='delete'?<>
        <p>Набор «{group?.name}» исчезнет. Слова и история повторений останутся в колоде.</p>
        <button className="primary danger" disabled={busy} onClick={()=>apply({action:'delete',key})}>Удалить только набор</button>
      </>:<>
        {editor==='save'&&mine.map(g=>{
          const included=current?state.card?.mine?.includes(g.key):selected?.mine.includes(g.key)
          return <button className="save-line" disabled={busy} key={g.key} onClick={()=>apply({action:'membership',key:g.key,cid:chosen,enabled:!included})}>
             {included?<Check size={18}/>:<Plus size={18}/>} {g.name}<small>{included?'Убрать':'Добавить'}</small></button>
        })}
        <form className="new-list" onSubmit={e=>{e.preventDefault();void apply({action:editor==='rename'?'rename':'create',name,key,cid:editor==='save'?chosen:undefined})}}>
          <label>{editor==='save'?'Или создай новый набор':'Название'}<input maxLength={48} required value={name} onChange={e=>rename(e.target.value)} placeholder="Например, Для отпуска"/></label>
          <button className="primary" disabled={busy||!name.trim()}>{editor==='rename'?'Сохранить':editor==='save'?'Создать и добавить':'Создать набор'}</button>
        </form>
      </>}
    </Sheet>}
  </div>
}
