import {useState} from 'react'
import {ArrowRight, Check, ChevronDown, Lightbulb, RefreshCw} from 'lucide-react'
import {Passport} from './LessonBanner'

function SwitchPair({items,value,onChange,title}:{
  items:[string,string],value:number,onChange:(n:number)=>void,title:string
}){
  return <div className="rl-switch" role="group" aria-label={title}>
    {items.map((label,i)=><button key={label} aria-pressed={value===i} onClick={()=>onChange(i)}>{label}</button>)}
  </div>
}

function Why({children}:{children:React.ReactNode}){
  return <details className="rl-why">
    <summary><Lightbulb size={17}/>Объясни подробнее<ChevronDown size={18}/></summary>
    {children}
  </details>
}

function Checkpoint({time}:{time:boolean}){
  const [pick,choose]=useState<number>()
  const options=time?["I don't remember ordering it.","I didn't remember ordering it."]:
    ['Я вспомнил, как заряжал телефон.','Я не забыл зарядить телефон.']
  const right=Number(!time)
  const feedback=time?[
    'Ты говоришь о памяти сейчас. Сам заказ мог быть вчера, но за время воспоминания отвечает don’t.',
    'С didn’t собеседник услышит «Тогда я не помнил». Здесь курьер уже у двери, а ты до сих пор не помнишь заказ.'
  ]:[
    'Так звучало бы I remembered charging my phone. В исходной фразе человек вовремя вспомнил о задаче.',
    'Сначала человек вспомнил, что нужно зарядить телефон, затем поставил его на зарядку.'
  ]
  return <section className="surface rl-check">
    <div className="rl-kicker">Проверь себя</div>
    {time?<h3>Курьер привёз заказ. Ты сейчас не помнишь, чтобы заказывал это вчера. Что ему скажешь?</h3>:
      <><h3 lang="en">I remembered to charge my phone.</h3><p>Что сказал собеседник?</p></>}
    <div className="options">
      {options.map((o,i)=><button key={i} lang={time?'en':'ru'} onClick={()=>choose(i)}
        aria-pressed={pick===i} className={pick===i?(i===right?'right':'wrong'):''}>
        <span>{i===0?'A':'B'}</span>{o}{pick===i&&(i===right?<Check size={18}/>:<RefreshCw size={17}/>)}
      </button>)}
    </div>
    {pick!=null&&<div role="status" className="rl-check-note">
      <strong>{pick===right?'Верно':'Попробуй ещё раз'}</strong> {feedback[pick]}
    </div>}
  </section>
}

function Meaning(){
  const [job,change]=useState(0)
  const events=['Положил паспорт','Вспомнил']
  return <>
    <section className="rl-scene">
      <div><span>По дороге в аэропорт</span><h2>Паспорт с собой?</h2>
        <p>В такси друг спросил про паспорт. Как ты потом расскажешь об этой поездке?</p>
      </div><Passport/>
    </section>
    <section className="surface rl-model">
      <h3>Что ты хочешь сказать?</h3>
      <SwitchPair items={['Вспомнил, как…','Не забыл…']} title="Выбери смысл" value={job} onChange={change}/>
      <div aria-live="polite">
        <div lang="en" className="rl-english">I remembered <em>{job?'to pack':'packing'}</em> my passport.</div>
        <p>{job?'Я не забыл положить паспорт в сумку.':'Я вспомнил, как клал паспорт в сумку.'}</p>
        <div className="rl-flow" aria-label="Порядок событий">
          <span><i>1</i>{events[job]}</span><ArrowRight size={18}/><span><i>2</i>{events[1-job]}</span>
        </div>
        <p className="rl-copy">{job?<>У тебя была задача. Ты вовремя о ней вспомнил и выполнил её. Поэтому <b>to pack</b>.</>:
          <>Уже в такси ты вспомнил, как убирал паспорт в сумку. Ты описываешь сам момент, поэтому выбираешь <b>packing</b>.</>}</p>
      </div>
      <Why>
        <p>Поменяй вариант выше. В обеих фразах стоит <b>remembered</b>, потому что ты рассказываешь, о чём вспомнил в прошлом. Меняется то, что было у тебя в голове.</p>
        <p><b>Remember + глагол с -ing</b> передаёт воспоминание о событии. Эту форму здесь называют герундием. Представь, что ты можешь описать сам момент.</p>
        <p><b>Remember + to + глагол</b> говорит о задаче, которую важно выполнить. Это инфинитив с to. В просьбе <i lang="en">Remember to pack your passport</i> дело ещё впереди.</p>
        <p>Порядок событий помогает с этими двумя значениями remember. С другими глаголами смысл может меняться по-другому.</p>
      </Why>
    </section>
    <Checkpoint time={false}/>
  </>
}

function Time(){
  const [past,change]=useState(0)
  return <>
    <section className="surface rl-model">
      <div className="rl-kicker">Когда ты пытаешься вспомнить?</div>
      <h2>Файл отправлен в понедельник</h2>
      <p>Сегодня среда. Коллега спрашивает, помнишь ли ты, как отправлял ему файл. Выбери, о каком моменте ты говоришь.</p>
      <SwitchPair items={['Сейчас','Вчера']} title="Когда ты не помнишь?" value={past} onChange={change}/>
      <div aria-live="polite">
        <div lang="en" className="rl-english">I <em>{past?"didn’t":"don’t"}</em> remember sending you the file.</div>
        <p>{past?'Я не помнил, чтобы отправлял тебе файл.':'Я не помню, чтобы отправлял тебе файл.'}</p>
        <p className="rl-copy">{past?'Во вторник ты ещё не мог вспомнить отправку. Удалось ли вспомнить сегодня, из этой фразы неизвестно.':
          'Файл отправлен в прошлом, а вспомнить это ты пытаешься сейчас. Поэтому don’t относится к remember, а sending описывает отправку.'}</p>
      </div>
      <Why>
        <p>Закрой часть после <b>remember</b>. Осталось «сейчас не помню» или «тогда не помнил»? Это решение определяет <b>don’t</b> или <b>didn’t</b>. После обоих нужна форма <b>remember</b> без окончания.</p>
        <p>Затем верни продолжение. Отправка уже была, ты пытаешься её вспомнить. Поэтому в обоих случаях остаётся <b>sending</b>.</p>
        <p>Русское «чтобы» легко сбивает с толку. В фразе «Я не помню, чтобы отправлял» ты говоришь о прошлом эпизоде. <i lang="en">I didn’t remember to send it</i> означает «Я забыл это отправить».</p>
      </Why>
    </section>
    <section className="surface rl-forms">
      <h3>Как меняется смысл</h3>
      <p>Сравни вопросы о письме.</p>
      <div lang="en">Do you remember <em>sending</em> it?</div>
      <p>Ты помнишь, как его отправлял?</p>
      <div lang="en">Did you remember <em>to send</em> it?</div>
      <p>Ты не забыл его отправить?</p>
      <details>
        <summary>Утверждение, отрицание и вопрос<ChevronDown size={17}/></summary>
        <table>
          <thead><tr><th>Вспоминаю эпизод</th><th>Помню о деле</th></tr></thead>
          <tbody>
            <tr><td><b>I remember calling.</b>Помню, как звонил.</td><td><b>I remembered to call.</b>Не забыл позвонить.</td></tr>
            <tr><td><b>I don’t remember calling.</b>Не помню, чтобы звонил.</td><td><b>I didn’t remember to call.</b>Забыл позвонить.</td></tr>
            <tr><td><b>Did you remember calling?</b>Ты тогда помнил, как звонил?</td><td><b>Did you remember to call?</b>Ты не забыл позвонить?</td></tr>
          </tbody>
        </table>
        <p>«Не помню, чтобы звонил» оставляет вопрос открытым. Человек мог позвонить и забыть об этом. «Забыл позвонить» обычно означает, что звонок не состоялся в нужный момент.</p>
      </details>
    </section>
    <Checkpoint time/>
    <section className="surface rl-forms">
      <h3>А если глагол другой?</h3>
      <p>В практике встретятся и фразы с <b>stop</b>. Здесь важно понять, что прекратилось и зачем человек остановился.</p>
      <div lang="en">We stopped <em>talking</em>.</div>
      <p>Мы перестали разговаривать. Сам разговор закончился.</p>
      <div lang="en">We stopped <em>to talk</em>.</div>
      <p>Мы остановились, чтобы поговорить. Разговор был целью остановки.</p>
      <p className="rl-copy">При переводе сначала пойми, что произошло. В следующих упражнениях названия конструкций будут скрыты.</p>
    </section>
  </>
}

export function RememberGuide({page,next,start,label,busy}:{
  page:0|1,next:()=>void,start:()=>void,label:string,busy:boolean
}){
  return <>
    {page===0?<Meaning/>:<Time/>}
    <div className="actions rl-actions">
      <button className="primary" disabled={busy} onClick={page===0?next:start}>
        {page===0?'Дальше · Время':label}<ArrowRight size={19}/>
      </button>
      {page===0&&<button className="link" disabled={busy} onClick={start}>{label}</button>}
    </div>
  </>
}
