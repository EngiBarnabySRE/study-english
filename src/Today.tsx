import {Fragment,useState} from 'react'
import {ArrowRight,BookOpen,ChartNoAxesColumn,Check,ChevronRight,ClipboardCheck,Compass,Flame,Gauge,House,Layers,LibraryBig,MessagesSquare,NotebookPen,PenLine,Settings2,Trophy,Target,Users} from 'lucide-react'
import type {Snapshot} from './main'
import {CourseBanner} from './GrammarCourse'
import './today.css'

export type Overview={
  state:Snapshot,day:string,goal:number,streak:number,activeDays:number,
  calendar:{day:string,count:number}[],week:Record<string,number>,right:Record<string,number>,
  daily:Record<string,number>,forecast:number[],gained:number,trend:number[],badges:[string,boolean][],
  drillCompleted:boolean,writingCompleted:boolean,
  grammar:{due:number,next:string,title:string,solved:number,total:number,errors:number},
  course:{due:number,solved:number,total:number,level:string,title:string,active:boolean},
  drills:{errors:number,modes:{name:string,attempts:number,correct:number}[]},
  dialogues:{completed:number,total:number,title:string},
  reading:{key:string,title:string,level:string,topic:string}
}
export type HubPanel='home'|'practice'|'stats'|'mistakes'
export type Course='cards'|'settings'|'pick'|'drills'|'grammar'|'course'|'dialogues'|'reading'|'library'|'feedback'|'friends'|HubPanel
export type Intent='quick'|'review'|'errors'|'next'|'menu'|'remember'
type Props={d:Overview, screen:HubPanel, go:(where:Course,initial?:Intent)=>void,
  setGoal:(n:number)=>void, all:()=>void, busy:boolean, feedback:boolean}
const plural=new Intl.PluralRules('ru')
function days(n:number){const form=plural.select(n);return n+' '+(form==='one'?'день':form==='few'?'дня':'дней')}
function activities(n:number){const form=plural.select(n);return n+' '+(form==='one'?'занятие':form==='few'?'занятия':'занятий')}
const date=(d:string)=>new Date(d+'T12:00')
const icons={cards:Layers,grammar:BookOpen,course:BookOpen,drills:PenLine,reading:NotebookPen,dialogues:MessagesSquare,
  mistakes:ClipboardCheck,library:LibraryBig,friends:Users}
type Row={to:keyof typeof icons, title:string, note:string, done?:boolean,intent?:Intent}
const friends:Row={to:'friends', title:'Друзья', note:'Сравнить результаты за 7 дней по приглашению'}
function Rows({items,go,daily}:{items:Row[],go:Props['go'],daily?:number}){
  return <div className="surface study-rows">{items.map(item=>{
    const Icon=icons[item.to]
    return <Fragment key={item.to}><button className={'study-row row-'+item.to} onClick={()=>go(item.to,item.intent)}>
      <span className="study-icon"><Icon size={21}/></span>
      <span>{item.title}<small>{item.note}</small></span>
      {item.done?<span className="tick" aria-label="Выполнено"><Check size={16}/></span>:<ChevronRight size={18}/>}
    </button>
    {item.to==='cards'&&daily!==undefined&&
      <button className="pace-home" onClick={()=>go('settings')}>
        <Gauge size={16}/>Темп · {daily ? daily+(plural.select(daily)==='one'?' новая':' новых')+' в день' : 'только повторения'}<ChevronRight size={15}/>
      </button>}
    </Fragment>
  })}</div>
}
function Chart({values,label,day,future=false}:{values:number[],label:string,day:string,future?:boolean}){
  const max=Math.max(...values,1)
  const base=date(day)
  return <div className="surface chart">
    <h3>{label}</h3>
    <div className="bars">{values.map((value,i)=>{
      const stamp=new Date(base);stamp.setDate(base.getDate()+i+(future?1:-6))
      return <div key={i}><span>{value}</span><i style={{height:Math.max(value/max*72,2)}}/>
        {stamp.toLocaleDateString('ru',{weekday:'short'})}</div>
    })}</div>
    {future&&<p>Сколько карточек уже назначено на каждый из следующих семи дней. Новые ответы изменят прогноз.</p>}
  </div>
}

function Progress({d,go}:{d:Overview,go:Props['go']}){
  const [detail,select]=useState(d.calendar.length-1)
  const active=d.calendar[detail]
  const labels={words:'Карточки',drills:'Тренировка слов',grammar:'Грамматика',reading:'Тексты',dialogues:'Диалоги'}
  const {state:s}=d
  return <div className="progress-page">
    <div className="surface calendar">
      <div className="line"><h3>Календарь</h3><b>{days(d.streak)} подряд</b></div>
      <p>{days(d.activeDays)} с занятиями за всё время</p>
      <div className="day-grid">
        {d.calendar.slice(0,7).map(v=><small key={v.day}>{date(v.day).toLocaleDateString('ru',{weekday:'short'})}</small>)}
        {d.calendar.map(({day,count},i)=>
          <button className={'density-'+(count>=15?3:count>=5?2:count?1:0)} key={day}
            aria-label={day+', действий '+count} aria-pressed={detail===i} onClick={()=>select(i)}>{date(day).getDate()}</button>)}
      </div>
      <p role="status">{date(active.day).toLocaleDateString('ru',{day:'numeric',month:'long'})} · {active.count?'Ответов и завершённых заданий — '+active.count:'Нет занятий'}</p>
    </div>
    <div className="surface chart">
      <h3>Последние 7 дней</h3>
      {Object.entries(labels).map(([k,label])=><div className="line stat-line" key={k}><span>{label}</span><b>{d.week[k]||0}</b></div>)}
      <p>Считаем ответы на карточки и упражнения, а также завершённые тексты и диалоги.</p>
      <div className="rule"/><div className="line"><b>Начато карточек</b><span>{s.seen} из {s.total}</span></div>
      <progress max={s.total} value={s.seen} aria-label="Начатые карточки"/>
      <p>За неделю добавилось {d.gained}. Курс грамматики · {d.course.solved} из {d.course.total}. Короткие темы · {d.grammar.solved} из {d.grammar.total}.</p>
    </div>
    <Rows items={[friends]} go={go}/>
    <Chart values={d.trend} label="Рост словаря · начатые карточки" day={d.day}/>
    <Chart values={d.forecast} label="Прогноз повторений" day={d.day} future/>
    <div className="surface chart"><h3>Тренировка слов за сегодня</h3>
      {!d.drills.modes.length?<p>После тренировки здесь появятся результаты по каждому режиму.</p>:
        d.drills.modes.map(m=><div key={m.name} className="line stat-line"><span>{m.name}</span><b>{m.correct} из {m.attempts}</b></div>)}
    </div>
    <div className="surface chart"><h3>Достижения</h3><div className="rewards">
      {d.badges.map(([name,done])=><div className={done?'earned':''} key={name}>
        <Trophy size={22}/>{name}<small>{done?'Получено':'Впереди'}</small>
      </div>)}
    </div><p>Дни без занятий сохраняют все полученные достижения. Учебный день начинается в 04:00 по времени сервера.</p></div>
    <p className="digest">В чате отправь /week для отчёта за неделю. Включить отчёт по воскресеньям — /weekly on, отключить — /weekly off.</p>
  </div>
}

export function Today({d,screen,go,setGoal,all,busy,feedback}:Props){
  const [edit,setEdit]=useState(false)
  const s=d.state
  const [fresh,learning,review]=s.counts
  const answered=s.week[6].reviews
  const g=d.grammar
  const c=d.course
  const takeShort=g.due>0&&!c.due
  const mistakes=g.errors+d.drills.errors
  const titles={home:'Сегодня',practice:'Практика',stats:'Прогресс',mistakes:'Дневник ошибок'}
  const plan:Row[]=[
    {to:'cards',title:'Карточки',note:s.card?'Новые '+fresh+' · В работе '+learning+' · Повторить '+review:
      'Сейчас нет карточек в очереди',done:answered>=5||(!s.card&&answered>0)},
    {to:takeShort?'grammar':'course',title:g.due||c.due?'Повторить грамматику':'Грамматика',
      note:takeShort?g.title:c.level+' · '+c.title,
      intent:takeShort?'review':'next',done:d.writingCompleted||(d.daily.grammar||0)>=4},
    {to:'drills',title:'Тренировка слов',note:d.drills.errors?'Ошибок для повтора · '+d.drills.errors:'До пяти заданий на запоминание',
      intent:d.drills.errors?'errors':'quick',done:d.drillCompleted||(d.daily.drills||0)>=5},
    {to:'reading',title:'Текст дня · '+d.reading.level,note:d.reading.title,done:!!d.daily.reading},
    {to:'dialogues',title:'Диалог',note:d.daily.dialogues?'Пройдено за сегодня · '+d.daily.dialogues:d.dialogues.title,
      intent:'next',done:!!d.daily.dialogues}
  ]
  const done=plan.filter(t=>t.done).length
  const next=plan.find(t=>!t.done&&(t.to!=='cards'||!!s.card))
  const target=s.card||answered?d.goal:Math.min(d.goal,4)
  const hit=done>=target
  const pct=Math.min(done/target,1)
  const extras:Row[]=[
    {to:'library',title:'Наборы и поиск',note:'Готовые и личные подборки'},
    {to:'drills',title:'Тренировка слов',note:'Перевод, пропуски, сборка фраз и тесты'},
    {to:'grammar',title:'Короткие уроки',note:'Грамматика от A1 до B2 · '+g.solved+' из '+g.total},
    {to:'mistakes',title:'Дневник ошибок',note:mistakes?'Ещё раз разобрать · '+mistakes:'Слова и грамматика'},
    {to:'reading',title:'Чтение',note:'Текст дня и библиотека'},
    {to:'dialogues',title:'Диалоги',note:'Сценариев · '+d.dialogues.total},
    friends
  ]
  const dateText=date(d.day).toLocaleDateString('ru',{weekday:'long',month:'long',day:'numeric'})
  return <div className="today">
    <header>
      {screen==='mistakes'?<button className="icon" aria-label="Назад" onClick={()=>go('practice')}><ChevronRight style={{transform:'rotate(180deg)'}}/></button>:
        <div className="logo"><Layers size={23}/></div>}
      <div className="title"><h1>{titles[screen]}</h1><small>{dateText}</small></div>
      <div className="streak" aria-label={days(d.streak)+' подряд'}><Flame size={17}/>{d.streak}</div>
      <button aria-label="Настройки" className="icon" onClick={()=>go('settings')}><Settings2/></button>
    </header>
    {screen==='home'&&<>
      <section className="goal-card">
        <div className="goal-copy">
          <button className="goal-label" onClick={()=>setEdit(!edit)} aria-expanded={edit}><Target size={17}/>Цель на день <PenLine size={14}/></button>
          <h2>{hit?'Цель достигнута!':'Осталось '+activities(target-done)}</h2>
          <p>{next?(hit?'Можно продолжить':'Дальше')+' · '+next.title:'Все разделы пройдены'}</p>
        </div>
        <div className="goal-ring"><svg viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="43"/>
          {pct>0&&<circle cx="50" cy="50" r="43" pathLength="100" strokeDasharray={pct*100+' 100'}/>}</svg><b>{done} / {target}</b></div>
        {edit&&<div className="goal-edit">
          <p>Сколько разделов хочешь пройти за день?</p>
          {target<d.goal&&<p>Сегодня карточек в очереди нет, поэтому достаточно четырёх разделов.</p>}
          <div>{[1,2,3,4,5].map(n=><button key={n} disabled={busy} aria-pressed={d.goal===n}
            onClick={()=>{setEdit(false);setGoal(n)}}>{n}</button>)}</div>
          <p>Карточки и тренировку засчитываем после пяти ответов или раньше, если задания закончились. Для грамматики достаточно четырёх ответов, одного самостоятельного перевода или пары заданий на повторение подробного урока. Для чтения и диалогов — по одной истории. Порядок выбираешь сам.</p>
        </div>}
        <button className="start-today" disabled={busy} onClick={()=>next?go(next.to,next.intent):go('practice')}>
          {next?(done?'Продолжить':'Начать занятие'):'Открыть практику'}<ArrowRight size={19}/>
        </button>
      </section>
      {s.needs_choice&&<div className="first-words surface">
        <b>Откуда брать новые слова?</b>
        <p>Бери слова из всей колоды или одного набора. Повторения всегда общие.</p>
        <div><button onClick={all} disabled={busy}>Вся колода</button><button disabled={busy} onClick={()=>go('pick')}>Выбрать набор</button></div>
      </div>}
      <div className="line day-heading"><h2>План на день</h2>
        <button onClick={()=>go('mistakes')}>Ошибки · {mistakes}<ChevronRight size={15}/></button></div>
      <Rows items={plan} go={go} daily={s.daily}/>
      <div className="friends-home"><Rows items={[friends]} go={go}/></div>
      {feedback&&<button className="home-feedback link" onClick={()=>go('feedback')}>Написать автору</button>}
    </>}
    {screen==='practice'&&<>
      <CourseBanner onClick={()=>go('course')} busy={busy} solved={c.solved} total={c.total}/>
      <Rows items={extras} go={go}/>
    </>}
    {screen==='stats'&&<Progress d={d} go={go}/>}
    {screen==='mistakes'&&<>
      <p className="hub-hint">{mistakes?'Вернись к заданиям, которые вызвали трудности.':'Здесь появятся задания, в которых ты ошибся. Пока можно потренироваться в любом разделе.'}</p>
      <Rows go={go} items={[
        {to:'grammar',title:'Грамматика',note:'Ошибок для разбора · '+g.errors,intent:'errors'},
        {to:'drills',title:'Тренировка слов',note:'Ошибок для повтора · '+d.drills.errors,intent:d.drills.errors?'errors':'menu'},
        {to:'cards',title:'Карточки Anki',note:'Забытые слова возвращаются по расписанию'}
      ]}/>
    </>}
    <nav className="day-nav" aria-label="Основные разделы">
      <button aria-current={screen==='home'?'page':undefined} onClick={()=>go('home')}><House/>Сегодня</button>
      <button onClick={()=>go('cards')}><Layers/>Слова</button>
      <button aria-current={screen==='practice'||screen==='mistakes'?'page':undefined} onClick={()=>go('practice')}><Compass/>Практика</button>
      <button aria-current={screen==='stats'?'page':undefined} onClick={()=>go('stats')}><ChartNoAxesColumn/>Прогресс</button>
    </nav>
  </div>
}
