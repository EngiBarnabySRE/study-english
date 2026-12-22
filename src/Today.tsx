import {Fragment,useState} from 'react'
import {ArrowRight,BookOpen,ChartNoAxesColumn,Check,ChevronRight,CircleHelp,ClipboardCheck,Compass,Flame,Gauge,GraduationCap,House,Layers,LibraryBig,MessagesSquare,NotebookPen,PenLine,Settings2,Target,Users} from 'lucide-react'
import type {Snapshot} from './main'
import {CourseBanner} from './GrammarCourse'
import './today.css'
import {Progress} from './Progress'

export type Overview={
  state:Snapshot,day:string,goal:number,streak:number,activeDays:number,
  calendar:{day:string,count:number}[],week:Record<string,number>,right:Record<string,number>,
  daily:Record<string,number>,forecast:number[],gained:number,trend:number[],badges:[string,boolean][],
  drillCompleted:boolean,writingCompleted:boolean,
  grammar:{due:number,next:string,title:string,solved:number,total:number,errors:number},
  course:{due:number,solved:number,total:number,level:string,title:string,active:boolean,errors:number},
  drills:{errors:number,modes:{name:string,attempts:number,correct:number}[]},
  dialogues:{completed:number,total:number,title:string},
  reading:{key:string,title:string,level:string,topic:string}
}
export type HubPanel='home'|'practice'|'stats'|'mistakes'
export type Course='cards'|'settings'|'pick'|'drills'|'grammar'|'course'|'dialogues'|'reading'|'library'|'feedback'|'friends'|'diary'|'start'|'guide'|HubPanel
export type Intent='quick'|'review'|'errors'|'next'|'menu'|'remember'|'known'
type Props={d:Overview, screen:HubPanel, go:(where:Course,initial?:Intent)=>void,
  setGoal:(n:number)=>void, busy:boolean, feedback:boolean, initData:string}
const plural=new Intl.PluralRules('ru')
function days(n:number){const form=plural.select(n);return n+' '+(form==='one'?'день':form==='few'?'дня':'дней')}
function activities(n:number){const form=plural.select(n);return n+' '+(form==='one'?'занятие':form==='few'?'занятия':'занятий')}
const date=(d:string)=>new Date(d+'T12:00')
const icons={cards:Layers,diary:GraduationCap,grammar:BookOpen,course:BookOpen,drills:PenLine,reading:NotebookPen,dialogues:MessagesSquare,
  mistakes:ClipboardCheck,library:LibraryBig,friends:Users}
type Row={to:keyof typeof icons, title:string, note:string, done?:boolean,intent?:Intent}
const friends:Row={to:'friends', title:'Друзья', note:'Пригласить в Telegram и сравнить результаты'}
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
export function Today({d,screen,go,setGoal,busy,feedback,initData}:Props){
  const [edit,setEdit]=useState(false)
  const s=d.state
  const [fresh,learning,review]=s.counts
  const answered=s.week[6].reviews
  const g=d.grammar
  const c=d.course
  const takeShort=g.due>0&&!c.due
  const mistakes=g.errors+c.errors+d.drills.errors
  const titles={home:'Сегодня',practice:'Практика',stats:'Прогресс',mistakes:'Дневник ошибок'}
  const plan:Row[]=[
    {to:'cards',title:'Карточки',note:s.card?'Новые '+fresh+' · В работе '+learning+' · Повторить '+review:
      s.extra_options.length?'Можно взять ещё новых карточек':'Сейчас нет карточек в очереди',
      done:answered>=5||((!s.card||s.extra_today)&&answered>0)},
    {to:takeShort?'grammar':'course',title:g.due||c.due?'Повторить грамматику':'Грамматика',
      note:takeShort?'Короткий урок · '+g.title:c.level+' · '+c.title,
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
    {to:'drills',title:'Тренировка слов',note:'Темы, уровни, 14 видов заданий и аудирование'},
    {to:'grammar',title:'Короткие уроки',note:'Грамматика от A1 до B2 · '+g.solved+' из '+g.total},
    {to:'mistakes',title:'Дневник ошибок',note:mistakes?'Ещё раз разобрать · '+mistakes:'Слова, курс и короткие уроки'},
    {to:'reading',title:'Чтение',note:'Текст дня и библиотека'},
    {to:'dialogues',title:'Диалоги',note:'Разговоры от A1 до B2 · '+d.dialogues.total},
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
        <b>Какие слова учить?</b>
        <p>Выбери уровень, и знакомые слова не придётся листать. Ещё можно начать с готового набора.</p>
        <div><button onClick={()=>go('start')} disabled={busy}>Выбрать уровень</button><button disabled={busy} onClick={()=>go('pick')}>Выбрать набор</button></div>
      </div>}
      <div className="line day-heading"><h2>План на день</h2>
        <button onClick={()=>go('mistakes')}>Ошибки · {mistakes}<ChevronRight size={15}/></button></div>
      <Rows items={plan} go={go} daily={s.daily}/>
      <div className="friends-home"><Rows items={[friends]} go={go}/></div>
      <div className="home-links">
        <button className="link" onClick={()=>go('guide')}><CircleHelp size={17}/>Что есть в приложении</button>
        {feedback&&<button className="link" onClick={()=>go('feedback')}>Написать автору</button>}
      </div>
    </>}
    {screen==='practice'&&<>
      <CourseBanner onClick={()=>go('course')} busy={busy} solved={c.solved} total={c.total}/>
      <Rows items={extras} go={go}/>
    </>}
    {screen==='stats'&&<Progress d={d} go={go} initData={initData}/>}
    {screen==='mistakes'&&<>
      <p className="hub-hint">{mistakes?'Вернись к заданиям, которые вызвали трудности.':'Здесь появятся задания, в которых ты ошибся. Пока можно потренироваться в любом разделе.'}</p>
      <Rows go={go} items={[
        {to:'diary',title:'Курс грамматики',note:'Ошибок для разбора · '+c.errors},
        {to:'grammar',title:'Короткие уроки',note:'Ошибок для разбора · '+g.errors,intent:'errors'},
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
