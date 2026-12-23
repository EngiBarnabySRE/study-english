import {useEffect,useRef,useState} from 'react'
import {ArrowLeft,ArrowRight,ChevronDown,CircleCheck,ClipboardCheck,RotateCcw} from 'lucide-react'
import {Problem,type Feedback,type Task} from './RememberLesson'
import {SheetPeek,type Api} from './Sheet'
import {hush,Speak} from './Speak'
import {count} from './drill-types'

type Note={id:string,context:string,answer:string,example:string,why:string}
type Topic={key:string,code:string,title:string,right:number,total:number,notes:Note[]}
type Round={token:string,index:number,total:number,right:number,done:boolean,best:number|null,
  task?:Task,result?:Feedback,passed?:boolean,due?:string|null,topics?:Topic[]}
const date=(s:string)=>new Date(s+'T12:00:00').toLocaleDateString('ru-RU',{day:'numeric',month:'long'})

function Mistakes({topic,api,sheet}:{topic:Topic,api:Api,sheet:boolean}){
  return <>
    {topic.notes.map(n=><article key={n.id} className="rl-review-item">
      <p>{n.context}</p>
      <small>Твой ответ</small><span lang="en">{n.answer}</span>
      <small>Верный ответ</small><b lang="en">{n.example}</b>
      <Speak text={n.example}/>
      <p>{n.why}</p>
    </article>)}
    {sheet&&<SheetPeek topic={topic.key} api={api}/>}
  </>
}

/** The test of a unit, or a short check that counts a familiar lesson as passed. */
export function Quiz({name,title,unit,api,close,lesson}:{
  name:string,title:string,unit:boolean,api:Api,close:(passed:boolean)=>void,lesson?:(key:string)=>void
}){
  const [q,update]=useState<Round>()
  const [busy,wait]=useState(false)
  const [error,fail]=useState('')
  const lock=useRef(false)
  async function send(action:string,more:{text?:string,picked?:number}={}){
    if(lock.current)return
    lock.current=true;wait(true);fail('')
    try{update(await api({action,key:name,token:q?.token,...more}));if(action!=='quiz_answer'&&action!=='quiz_rate')window.scrollTo(0,0)}
    catch(e){fail(e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Открой задание ещё раз.')}
    finally{lock.current=false;wait(false)}
  }
  useEffect(()=>{void send('quiz')},[])
  useEffect(()=>hush,[q?.token])
  const passed=!!q?.done&&!!q.passed
  const leave=()=>close(passed)
  const weak=q?.topics?.filter(t=>t.right<t.total)??[]
  return <div className="grammar gc rl">
    <header>
      <button className="icon" aria-label="Назад" disabled={busy} onClick={leave}><ArrowLeft/></button>
      <div className="title"><h1>{unit?'Тест блока':'Проверка темы'}</h1><small>{title}</small></div>
      {q&&!q.done&&<button className="link" disabled={busy} onClick={leave}>Выйти</button>}
    </header>
    {error&&<div className="message" role="alert">{error}<button onClick={()=>send('quiz')}>Обновить</button></div>}
    {!q&&busy&&<p role="status">Готовим вопросы…</p>}
    {q?.task&&<>
      <Problem key={q.task.id+q.index} label={unit?'Все темы блока вперемешку':'Без теории и подсказок'} session={{...q,task:q.task,retry:false}}
        send={text=>void send('quiz_answer',{text})} busy={busy} api={api} quiz/>
      {q.result&&<div className="actions rl-actions">
        {q.result.uncertain?<div className="gr-grade">
          <button disabled={busy} onClick={()=>send('quiz_rate',{picked:0})}>Есть ошибка</button>
          <button disabled={busy} onClick={()=>send('quiz_rate',{picked:1})}>Смысл и форма верны</button>
        </div>:
          <button className="primary" disabled={busy} onClick={()=>send('quiz_next')}>{q.index+1===q.total?'Итог':'Дальше'}<ArrowRight size={18}/></button>}
      </div>}
      {!q.result&&!q.index&&<p className="rl-save">{unit?'Десять новых вопросов. Ответ сохраняется сразу, можно выйти и продолжить позже.':
        'Пять переводов. Если верны хотя бы четыре, урок засчитаем.'}</p>}
    </>}
    {q?.done&&<>
      <section className="surface rl-results qz-score">
        {q.passed?<CircleCheck size={40}/>:<ClipboardCheck size={40}/>}
        <h2>{q.right} из {q.total}</h2>
        <p>{unit?q.right===q.total?'Без единой ошибки. Блок ты знаешь.':q.passed?'Тест пройден. Осталось разобрать '+count(q.total-q.right,'ошибку','ошибки','ошибок')+'.':
            'Блок пока держится не полностью. Ниже видно, к каким темам вернуться.':
          q.passed?'Урок засчитан. '+(q.due?'Вернёмся к теме '+date(q.due)+', чтобы проверить память.':''):
            'Чтобы засчитать урок, нужно хотя бы четыре верных ответа. Начни с теории, там всё разобрано по шагам.'}</p>
        {unit&&q.best!=null&&q.best>q.right&&<p>Лучший результат · {q.best} из {q.total}</p>}
      </section>
      {unit&&<section className="surface qz-topics">
        <h3>По темам</h3>
        {q.topics!.map(t=>t.notes.length?<details key={t.key}>
          <summary><span>{t.title}</span><b>{t.right} / {t.total}</b><ChevronDown size={18}/></summary>
          <Mistakes topic={t} api={api} sheet/>
          {lesson&&<button className="link" onClick={()=>lesson(t.key)}>Открыть урок<ArrowRight size={16}/></button>}
        </details>:<div className="line" key={t.key}><span>{t.title}</span><b>{t.right} / {t.total}</b></div>)}
        {!!weak.length&&<p>Записали в дневник ошибок, там их можно повторить.</p>}
      </section>}
      {!unit&&!!weak.length&&<section className="surface qz-topics"><details open={!q.passed}>
        <summary><span>Разбор ответов</span><ChevronDown size={18}/></summary>
        <Mistakes topic={weak[0]} api={api} sheet={q.passed!}/></details></section>}
      <div className="actions rl-actions">
        <button className="primary" disabled={busy} onClick={leave}>{unit?'К курсу':q.passed?'К курсу':'К уроку'}<ArrowRight size={18}/></button>
        {(unit||!q.passed)&&<button className="link" disabled={busy} onClick={()=>send('quiz_again')}><RotateCcw size={16}/>{unit?'Пройти ещё раз':'Попробовать с другими фразами'}</button>}
      </div>
    </>}
  </div>
}
