import {useEffect,useRef,useState} from 'react'
import {ArrowLeft,ArrowRight,Check,ChevronRight,CircleCheck,RotateCcw,Lightbulb,BookOpen,PenLine} from 'lucide-react'
import './grammar.css'
import {RememberLesson, History, deepKey, lessonAction, type LessonProgress} from './RememberLesson'
import {LessonBanner} from './LessonBanner'
import {learnVoices,Speak} from './Speak'
import { fetchAgain } from './net'

type Tab='roadmap'|'review'|'errors'
type Kind='write'|'review'|'retry'
type Mode='choice'|Kind
type Lesson={
  key:string, level:string, title:string, rule:string, example:string, translation:string,
  contrast:string, contrastTranslation:string, check:string, total:number, solved:number, active:boolean,
  written:boolean, writing:boolean, complete:boolean, step:number|null, due:string|null, ready:boolean
}
type Task={done:boolean, key:string, token:string, context:string, prompt:string, options:string[],
  picked:number|null, correct?:number, why?:string, total:number, left:number, errors:number}
type Recall={mode:Kind, token:string, context:string, prompt?:string, done:boolean, revealed:boolean,
  answer?:string,example?:string,why?:string,success?:boolean,due?:string,gap?:number}
type Plan={
  deep:LessonProgress,
  trends:{key:string,mode:Mode,previous:number,oldOk:number,current:number,nowOk:number}[]
  lessons:Lesson[], daily:{next:string,due:number,solved:number,total:number,errors:number},
  stats:Record<Mode,{attempts:number,correct:number}>, intervals:number[],
  diary:{id:string,key:string,day:string,mode:Mode,answer:string,context:string,example:string,why:string,fixed:boolean}[],
  recent:{day:string,key:string,correct:boolean,gap:number}[]
}
const labels={choice:'По вариантам', write:'Самостоятельно', review:'После сна', retry:'Исправления'}
const tabs={roadmap:'Маршрут',review:'Повторить',errors:'Ошибки'}
function day(d:string){return new Date(d+'T12:00:00').toLocaleDateString('ru-RU',{day:'numeric',month:'short'})}
function nextDate(l:Lesson){
  return l.ready?'Пора повторить':l.due?'Повторение '+day(l.due):l.step!=null?'Повторения пройдены':''
}

function Theory({lesson:l}:{lesson:Lesson}){
  return <div className="theory">
    <p>{l.rule}</p>
    <div className="paired">
      <div><Speak text={l.example}/><b lang="en">{l.example}</b><p>{l.translation}</p></div>
      <div><Speak text={l.contrast}/><b lang="en">{l.contrast}</b><p>{l.contrastTranslation}</p></div>
    </div>
    <div className="self-test"><Lightbulb size={20}/><p>{l.check}</p></div>
  </div>
}


export function Grammar({initData,close,course,initial='roadmap'}:{
  initData:string,close:()=>void,course:()=>void,initial?:Tab|'next'|'remember'
}){
  const [plan,load]=useState<Plan>()
  const [tab,setTab]=useState<Tab>(initial==='next'||initial==='remember'?'roadmap':initial)
  const [detailed,showDetailed]=useState<'auto'|'guide'|null>(initial==='remember'?'auto':null)
  const deep=plan?.deep
  function openDetailed(guide=false){
    showDetailed(guide?'guide':'auto')
    window.scrollTo(0,0)
  }
  const [level,selectLevel]=useState('')
  const [lesson,select]=useState<Lesson>()
  const [task,setTask]=useState<Task>()
  const [recall,setRecall]=useState<Recall>()
  const [draft,write]=useState('')
  const [busy,setBusy]=useState(false)
  const [error,fail]=useState('')
  const lock=useRef(false)
  const drafts=useRef(new Map<string,string>())
  const lessons=plan?.lessons||[]
  const levels=Array.from(new Set(lessons.map(l=>l.level)))
  const visible=lessons.filter(l=>l.level===level)
  const completed=visible.filter(l=>l.complete).length
  const picked=task?.picked!=null
  const correct=picked && task?.correct===task?.picked
  const byKey=(k:string)=>lessons.find(l=>l.key===k)!
  const daily=plan&&byKey(plan.daily.next)
  const scheduled=lessons.filter(l=>l.due).sort((a,b)=>a.due!.localeCompare(b.due!))
  const next=daily?.level===level?daily:
    scheduled.find(l=>l.level===level&&l.ready)??visible.find(l=>l.writing||l.active)??
    visible.find(l=>!l.complete)??scheduled.find(l=>l.level===level)??visible[0]
  const afterPractice=tab==='roadmap'&&completed<visible.length?next:daily
  const deepNext=next?.key===deepKey&&deep&&(deep.ready||(!next.ready&&deep.started&&!deep.done))
  const wrong=plan?.diary.filter(d=>!d.fixed)||[]
  const fixed=plan?.diary.filter(d=>d.fixed)||[]

  async function api(body?:object){
    const res=await fetchAgain('/api/grammar',{
      headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'},
      method:body?'POST':'GET',body:body?JSON.stringify(body):undefined, signal:AbortSignal.timeout(20000)
    })
    const data=await res.json()
    if(!res.ok)throw new Error(typeof data.detail==='string'?data.detail:'Не удалось открыть задание.')
    learnVoices(data.voice)
    return data
  }
  async function run(fn:()=>Promise<void>){
    if(lock.current)return
    lock.current=true;setBusy(true);fail('')
    try{await fn();window.scrollTo(0,0)}
    catch(e){fail(e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Проверь подключение и открой тему заново.')}
    finally{lock.current=false;setBusy(false)}
  }
  function open(l?:Lesson){
    if(recall&&!recall.done&&!recall.revealed&&draft)drafts.current.set(recall.token,draft)
    select(l);setTask(undefined);setRecall(undefined);write('');fail('');window.scrollTo(0,0)
    if(l)selectLevel(l.level)
  }
  async function begin(l:Lesson,mode:Kind|'start'|'info',id?:string){
    if(mode==='info'){open(l);return}
    const data=await api({action:mode,key:l.key,token:id})
    open(l)
    if(mode==='start')setTask(data)
    else{
      setRecall(data)
      write(drafts.current.get(data.token)??'')
      drafts.current.delete(data.token)
    }
  }
  async function recommend(l:Lesson,progress=deep){
    if(l.key===deepKey&&progress&&(progress.ready||(!l.ready&&progress.started&&!progress.done))){
      openDetailed()
      return
    }
    return begin(l,l.ready?'review':l.active?'start':l.writing||l.solved===l.total&&!l.written?'write':'info')
  }
  function reload(target:Tab=tab,go=false){
    return run(async()=>{
      const data:Plan=await api();load(data);setTab(target);open()
      const l=data.lessons.find(item=>item.key===data.daily.next)!
      if(!level)selectLevel(l.level)
      if(go)await recommend(l,data.deep)
    })
  }
  function request(action:'answer'|'next'|'reveal'|'rate',value?:number){
    return run(async()=>{
      const data=await api({action,key:lesson!.key,token:task?.token||recall?.token,picked:value,
        text:action==='reveal'?draft:undefined})
      if(task)setTask(data);else setRecall(data)
      if(data.done)load(await api())
    })
  }
  useEffect(()=>{void reload(tab,initial==='next')},[])
  const launch=(l:Lesson,mode:Kind|'start',id?:string)=>run(()=>begin(l,mode,id))
  const back=()=>lesson?reload():close()
  if(detailed&&deep)return <RememberLesson initial={deep} api={api} guide={detailed==='guide'} close={()=>{
    if(initial==='remember'){close();return}
    showDetailed(null);void reload()
  }}/>
  function lessonRow(l:Lesson,review=false){
    return <button key={l.key} disabled={busy} onClick={()=>review&&l.ready?launch(l,'review'):open(l)}>
      <span className={'lesson-number '+(l.complete?'complete':'')}>{l.complete?<Check size={21}/>:lessons.indexOf(l)+1}</span>
      <span>{l.title}<small>{review?nextDate(l)+' · '+(l.step||0)+' из '+plan!.intervals.length:
        l.key===deepKey&&deep?.passed?'Подробный урок пройден':
        (l.active||l.writing?'Продолжить · ':'')+l.solved+'/'+l.total+' с выбором · '+(l.written?'Самостоятельно ✓':'Без подсказки '+(l.writing?'…':'0/1'))}</small></span>
      <ChevronRight size={18}/>
    </button>
  }
  function journal(entries:Plan['diary']){
    return entries.map(d=><article key={d.id} className="surface gr-entry">
      <small>{day(d.day)} · {labels[d.mode]} · {byKey(d.key).title}</small>
      <p>{d.context}</p>
      <details><summary>Ответ и разбор</summary>
        <p>Твой ответ · <span lang="en">{d.answer||'Устно'}</span></p>
        <b lang="en">{d.example}</b><p>{d.why}</p>
      </details>
      <button className="link" disabled={busy} onClick={()=>launch(byKey(d.key),'retry',d.id)}>
        <RotateCcw size={16}/>Попробовать ещё раз</button>
    </article>)
  }
  return <div className="grammar">
    <header>
      <button className="icon" aria-label="Назад" onClick={back} disabled={busy}><ArrowLeft/></button>
      <div className="title"><h1>Короткие уроки</h1>
        <small>{lesson?lesson.level+' · '+lesson.title:plan?'Пройдено тем · '+plan.daily.solved+' из '+plan.daily.total:'В контексте'}</small></div>
      {!lesson&&<button className="link" onClick={course}>Весь курс<ChevronRight size={16}/></button>}
    </header>
    {lesson&&<button className="gr-level-switch" disabled={busy} onClick={()=>reload('roadmap')}>
      Сменить уровень <span aria-hidden="true">{levels[0]}–{levels[levels.length-1]}<ChevronRight size={18}/></span>
    </button>}
    {error&&<div className="message" role="alert">{error}<button onClick={()=>reload()}>К темам</button></div>}
    {!plan&&busy&&<p role="status">Загружаем темы…</p>}
    {!lesson&&plan&&next&&<>
      <nav className="gr-tabs" aria-label="Грамматика">
        {(Object.keys(tabs) as Tab[]).map(t=><button key={t} aria-pressed={t===tab} disabled={busy} onClick={()=>setTab(t)}>
          {tabs[t]}{t==='review'&&plan.daily.due?' '+plan.daily.due:t==='errors'&&wrong.length?' '+wrong.length:''}
        </button>)}
      </nav>
      {tab==='roadmap'&&<>
        <div className="line gr-level-label">
          <b>Выбери уровень</b><small>Пройдено {completed} из {visible.length}</small>
        </div>
        <div className="levels" role="group" aria-label="Уровень">
          {levels.map(l=><button key={l} disabled={busy} aria-pressed={l===level} onClick={()=>selectLevel(l)}>{l}</button>)}
        </div>
        <section className="surface gr-next">
          <small>{deepNext&&deep.ready||next.ready?'Пора повторить':completed===visible.length?'Уровень пройден':'Следующий шаг'} · {next.level}</small>
          <h2>{next.title}</h2>
          <progress max={visible.length} value={completed} aria-label={'Пройденные темы '+level}/>
          <p>{deepNext?(deep.ready?'Две новые фразы без подсказок.':'Продолжи подробный урок с последнего задания.'):next.ready?'Переведи новую фразу без подсказок.':next.writing||next.solved===next.total&&!next.written?
            'Остался самостоятельный перевод.':'Сравни два примера, выбери формы и переведи новую фразу самостоятельно.'}</p>
          <button className="primary" disabled={busy} onClick={()=>run(()=>recommend(next))}>
            {deepNext?lessonAction(deep):next.ready?'Повторить':next.active||next.writing?'Продолжить':'Открыть тему'}<ArrowRight size={18}/></button>
        </section>
        {level==='B2'&&deep&&!deepNext&&<LessonBanner disabled={busy} onClick={()=>openDetailed()}
          label={deep.started&&!deep.done||deep.ready?lessonAction(deep):'Открыть урок'}/>}
        <div className="surface lesson-list">{visible.map(l=>lessonRow(l))}</div>
        <p className="grammar-note">Можно начать с любого уровня. В коротком уроке тема засчитывается после теста и успешного перевода, в подробном — после всей практики. Повторения учитываются отдельно.</p>
      </>}
      {tab==='review'&&<>
        <h2>{plan.daily.due?'К повторению сегодня · '+plan.daily.due:'На сегодня повторений нет'}</h2>
        <p>После занятия переведи новую фразу через {plan.intervals.join(', ')} дней. Интервал считаем от последнего повторения. После ошибки вернём тему завтра.</p>
        {deep?.passed&&<>
          <div className="surface lesson-list gr-schedule">
            <button disabled={busy} onClick={()=>openDetailed()}>
              <span className="lesson-number"><BookOpen size={20}/></span>
              <span>Подробный урок · Remember
                <small>{deep.ready?lessonAction(deep):deep.due?'Повторение '+day(deep.due):'Повторения пройдены'} · {deep.step} из {plan.intervals.length}</small>
              </span>
              <ChevronRight size={18}/>
            </button>
          </div>
          <History progress={deep}/>
        </>}
        {scheduled.length>0?<div className="surface lesson-list gr-schedule">{scheduled.map(l=>lessonRow(l,true))}</div>:
          !deep?.passed&&<button className="link" onClick={()=>setTab('roadmap')}>К маршруту <ArrowRight size={17}/></button>}
        {!!plan.recent.length&&<section className="surface gr-stats"><b>Последние повторения</b>
          {plan.recent.map((r,i)=><div key={i} className="line"><span>{byKey(r.key)?.title}
            <small>{day(r.day)} · перерыв {r.gap} дн.</small></span><b>{r.correct?'Верно':'Повторить'}</b></div>)}
        </section>}
      </>}
      {tab==='errors'&&<>
        <h2>{wrong.length?'Разобрать ошибки · '+wrong.length:'Активных ошибок нет'}</h2>
        <p>Попробуй восстановить ответ по памяти. После верного ответа запись останется в исправленных.</p>
        {journal(wrong)}
        {fixed.length>0&&<details className="gr-fixed"><summary>Исправлено · {fixed.length}</summary>{journal(fixed)}</details>}
        {!!plan.trends.length&&<details className="surface gr-stats"><summary>Динамика по темам</summary>
          <p>Верные ответы за предыдущие семь дней и за последние семь. Прочерк означает, что попыток не было.</p>
          {plan.trends.map(t=><div key={t.key+t.mode} className="line">
            <span>{byKey(t.key).title}<small>{labels[t.mode]}</small></span>
            <b style={{whiteSpace:'nowrap'}}>{t.previous?t.oldOk+'/'+t.previous:'—'} → {t.current?t.nowOk+'/'+t.current:'—'}</b>
          </div>)}
        </details>}
      </>}
      <section className="surface gr-stats"><b>Короткие уроки · верно из всех попыток</b>
        {(Object.keys(labels) as Mode[]).map(m=><div className="line" key={m}><span>{labels[m]}</span>
          <b>{plan.stats[m].correct} / {plan.stats[m].attempts}</b></div>)}
      </section>
    </>}
    {lesson&&!task&&!recall&&<>
      {lesson.key===deepKey&&deep&&<LessonBanner disabled={busy} onClick={()=>openDetailed()}
        label={deep.ready||deep.started&&!deep.done?lessonAction(deep):'Открыть урок'}/>}
      <section className="surface lesson"><h2>{lesson.title}</h2><Theory lesson={lesson}/></section>
      <div className="actions"><button disabled={busy} className="primary" onClick={()=>launch(lesson,'start')}>
        {lesson.active?'Продолжить':lesson.solved===lesson.total?'Пройти ещё раз':'К практике'}<ArrowRight size={19}/>
      </button><button disabled={busy} className="link" onClick={()=>launch(lesson,lesson.ready?'review':'write')}>
        <PenLine size={17}/>{lesson.ready?'Повторить без подсказок':'Самостоятельный перевод'}</button></div>
    </>}
    {lesson&&task&&!task.done&&<>
      <section className="surface practice" key={task.token}>
        <div className="line"><small>Осталось заданий — {task.left}</small>
          <small>Ошибок — {task.errors}</small></div>
        <progress max={task.total} value={task.total-task.left+(correct?1:0)} aria-label="Выполнено"/>
        <p>{task.context}</p>
        <div className="task-prompt" lang="en">{task.prompt.split('___')[0]}
          <b>{task.correct===undefined?'___':task.options[task.correct]}</b>{task.prompt.split('___')[1]}</div>
        <div className="options">
          {task.options.map((option,i)=><button key={i} lang="en" onClick={()=>request('answer',i)}
            className={task.correct===i?'right':task.picked===i?'wrong':''} disabled={busy||picked}>
            <span>{String.fromCharCode(65+i)}</span>{option}
            {task.correct===i&&<Check size={20} aria-label="Верно"/>}
            {task.picked===i&&task.correct!==i&&<RotateCcw size={17} aria-label="Твой ответ"/>}
          </button>)}
        </div>
        {picked&&<div className="result-info" role="status">
          <b>{correct?'Верно!':'Вернёмся к этому заданию'}</b>
          <p>{task.why}</p>
        </div>}
        <details><summary><BookOpen size={17}/>Посмотреть правило</summary><Theory lesson={lesson}/></details>
      </section>
      {picked&&<div className="actions"><button disabled={busy} className="primary" onClick={()=>request('next')}>
        {correct&&task.left===1?'Итог':'Дальше'}<ArrowRight size={19}/></button></div>}
    </>}

    {lesson&&task?.done&&<section className="surface grammar-done">
      <CircleCheck size={50}/><h2>Задания с выбором пройдены</h2>
      <p>Верно {task.total} из {task.total}. Ошибок за круг — {task.errors}.</p>
      <button className="primary" disabled={busy} onClick={()=>launch(lesson,byKey(lesson.key).ready?'review':'write')}>Теперь без подсказки</button>
      <button className="link" disabled={busy} onClick={()=>reload()}>К темам</button>
    </section>}
    {lesson&&recall&&!recall.done&&<section className="surface gr-response">
      <small>{labels[recall.mode]}</small>
      <h2>{recall.context}</h2>
      {recall.prompt&&<b lang="en">{recall.prompt}</b>}
      {!recall.revealed?<form onSubmit={e=>{e.preventDefault();void request('reveal')}}>
        <label>{recall.prompt?'Впиши пропуск':'Переведи на английский'}
          <textarea lang="en" autoCorrect="off" spellCheck={false} autoComplete="off" maxLength={400} rows={3}
            placeholder="Твой ответ" value={draft} onChange={e=>write(e.target.value)}/></label>
        <button disabled={busy||!draft.trim()} className="primary">Сравнить с примером</button>
        {!draft.trim()&&<button type="button" className="link" disabled={busy} onClick={()=>request('reveal')}>Ответил устно</button>}
      </form>:<>
        <div className="paired">
          {recall.answer&&<div><small>Твой ответ</small><b lang="en">{recall.answer}</b></div>}
          <div>{recall.example&&<Speak text={recall.example}/>}<small>Один из вариантов</small><b lang="en">{recall.example}</b></div>
        </div>
        <p>{recall.why}</p>
        <p>Оцени форму и смысл сам. Другие слова и сокращения допустимы.</p>
        <div className="gr-grade">
          <button disabled={busy} onClick={()=>request('rate',0)}>Повторить</button>
          <button disabled={busy} onClick={()=>request('rate',1)}>Получилось</button>
        </div>
      </>}
    </section>}
    {recall?.done&&afterPractice&&<section className="surface grammar-done">
      <CircleCheck size={48}/><h2>{recall.success?'Получилось':'Ошибка в дневнике'}</h2>
      {recall.due&&<p>Следующее повторение · {day(recall.due)}</p>}
      {recall.gap!=null&&<p>Перерыв перед этой попыткой · {recall.gap} дн.</p>}
      <button className="primary" disabled={busy} onClick={()=>recall.success?run(()=>recommend(afterPractice)):reload('errors')}>
        {recall.success?'Следующий шаг':'К разбору ошибок'}</button>
      <button className="link" disabled={busy} onClick={()=>reload()}>К темам</button>
    </section>}
  </div>
}
