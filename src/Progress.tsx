import {useEffect,useState} from 'react'
import {Award,BookOpen,CalendarCheck,ChevronRight,Flame,Flag,GraduationCap,Info,Layers,Medal,MessagesSquare,PenLine,Timer,Trophy,Users} from 'lucide-react'
import type {Course,Intent,Overview} from './Today'
import {ActivityCalendar} from './ActivityCalendar'
import {Forecast,Trends} from './ProgressPlot'
import {type History,daysLabel,duration,label,num,quantity,sum} from './progressData'
import './progress.css'

type Props={d:Overview,go:(where:Course,initial?:Intent)=>void,initData:string}
type Panel={d:Overview,data:History}
const tabs=['Обзор','Календарь','Награды']
function milestones(total:number){
  const marks=[1,10,25,50,100,150,200,300,400,500,750]
  for(let n=1000;n<total;n+=500)marks.push(n)
  return [...marks.filter(n=>n<total),total]
}
function Summit(){
  return <svg className="pg-art" viewBox="0 0 240 150" aria-hidden="true">
    <defs>
      <linearGradient id="pg-ice" x1=".16" y1="0" x2=".38" y2="1">
        <stop stopColor="#91e6ff"/><stop offset="1" stopColor="#2280ea"/>
      </linearGradient>
      <linearGradient id="pg-shadow" x2=".3" y2="1">
        <stop stopColor="#2269d9"/><stop offset="1" stopColor="#0c4598"/>
      </linearGradient>
      <radialGradient id="pg-glow">
        <stop stopColor="#fff" stopOpacity=".46"/><stop offset="1" stopColor="#fff" stopOpacity="0"/>
      </radialGradient>
    </defs>
    <circle cx="151" cy="63" r="77" fill="url(#pg-glow)"/>
    <g fill="#d3f4ff"><circle cx="113" cy="17" r="1.7"/><circle cx="70" cy="66" r="1.4"/>
      <circle cx="199" cy="49" r="2"/><circle cx="53" cy="33" r="1.3"/>
      <path d="m86 34 2 6 6 2-6 2-2 6-2-6-6-2 6-2zM211 16l2 5 5 2-5 2-2 5-2-5-5-2 5-2z"/>
    </g>
    <path fill="#6dd3ff" opacity=".52" d="M25 132 99 64l32 35 64-30 11 7 34-27v101H20Z"/>
    <path fill="url(#pg-ice)" d="m38 150 65-58 12 1 37-47 25 32 9 4 54 61v7Z"/>
    <path fill="url(#pg-shadow)" d="m152 46 25 32 9 4 54 61v7H113l41-58-6-7 10-11Z"/>
    <path fill="#f2ffff" d="m152 46 25 32-15-8-5 7-10-10-7 13-4-4-16 11Z"/>
    <path fill="#abdfff" d="m152 46 25 32-15-8-5 7 1-6Z"/>
    <path fill="#125abd" d="m0 150 48-44 17 7 22-9 35 20 17-5 23 7 52-42 26 21v45Z"/>
    <path fill="#093c8f" d="m187 123 27-39 26 21v45H122Z"/>
    <path fill="#60b7f6" d="m152 134 62-50-22 30Z"/>
    <path fill="none" stroke="#edfbff" strokeWidth="2.5" strokeLinecap="round" strokeDasharray="3 6" d="M56 147c16-25 78-15 65-32s-9-15 9-23q19-6 18-22"/>
    <circle cx="130" cy="92" r="3.4" fill="white"/>
    <path stroke="#123d82" strokeWidth="3" strokeLinecap="round" d="M152 46V13"/>
    <path fill="#ffcc54" d="M153 13c12-8 21 9 36 0l-6 10 6 9c-14 8-24-8-36 0Z"/>
    <path fill="#ff9743" d="M173 15q9 3 16-2l-6 10 6 9q-8 4-16-1Z"/>
    <circle cx="152" cy="12" r="2.7" fill="#ffe69c"/>
  </svg>
}

function Journey({d,data,calendar,known}:Panel&{calendar:()=>void,known:()=>void}){
  const {seen,total,headings,leveled,known_count=0}=d.state
  const available=total-known_count
  const [details,showDetails]=useState(false)
  const next=milestones(available).find(n=>n>seen)??available
  const remaining=next-seen
  const timing=sum(data.days).ms
  return <section className="pg-hero">
    <Summit/>
    <div className="pg-climb">
      <button className="pg-count-help" aria-expanded={details} aria-controls="collection-totals" onClick={()=>showDetails(!details)}>
        <Layers size={17}/>Начато карточек<Info size={15}/>
      </button>
      <div><b>{num(seen)}</b> из {num(total)}</div>
      <p>{remaining<=0?'Новых карточек нет':!seen?'Всё впереди':'До '+num(next)+' ещё '+num(remaining)}</p>
    </div>
    <div className="pg-track" role="progressbar" aria-label="Начато карточек в колоде" aria-valuenow={seen} aria-valuemin={0} aria-valuemax={total}>
      <i style={{width:(total?seen/total*100:0)+'%'}}/>
    </div>
    <button type="button" className="pg-known" onClick={known}>
      <BookOpen size={17}/>Уже знаю<b>{num(known_count)}</b><ChevronRight size={17}/>
    </button>
    <div className="pg-breakdown" hidden={!details} id="collection-totals">
      {headings!==total&&<div><span>Всего карточек</span><b>{num(total)}</b></div>}
      <div><span>Разных слов и выражений</span><b>{num(headings)}</b></div>
      <div><span>Начато</span><b>{num(seen)}</b></div>
      <div><span>Уже знаю</span><b>{num(known_count)}</b></div>
      <div><span>Осталось новых</span><b>{num(available-seen)}</b></div>
      {headings>leveled&&<div><span>Без метки уровня</span><b>{num(headings-leveled)}</b></div>}
      <p>В стандартной колоде на каждое слово или выражение приходится одна карточка. Она считается начатой после первой оценки, даже если входит в несколько наборов.</p>
      <p>Слова из «Уже знаю» не попадают в повторения и не засчитываются как ответы.</p>
      <p>Повторения идут по общему расписанию. Уровень A1–C2 зависит от значения в примере и служит ориентиром.</p>
    </div>
    <button className="pg-summary" aria-label="Открыть календарь активности" onClick={calendar}>
      <span><b>{num(data.days.length)}</b>Дней занятий</span>
      <span><b>{daysLabel(data.longest)}</b>Лучшая серия</span>
      <span><b>{duration(timing,true)}</b>На карточки</span>
    </button>
  </section>
}

function Memory({d,data}:Panel){
  const labels=['Снова','Трудно','Хорошо','Легко']
  const total=data.grades.reduce((a,b)=>a+b,0)
  return <section className="surface pg-box pg-memory">
    <h2>Как ты отвечаешь</h2>
    <p>{quantity(total,'оценка','оценки','оценок')} за всё время</p>
    {total>0&&<>
      <div className="pg-stack" aria-hidden="true">
        {data.grades.map((n,i)=>n>0&&<i key={i} data-grade={i} style={{flex:n}}/>)}
      </div>
      <div className="pg-ratings">{data.grades.map((n,i)=>
        <div key={i}><span><i data-grade={i}/>{labels[i]}</span>
          <b>{num(n)}</b><small>{Math.round(100*n/total)}%</small>
        </div>)}
      </div>
    </>}
    <div className="pg-interval">
      <GraduationCap size={24}/>
      <span><b>Интервал от 21 дня</b>
        <small>{num(data.mature)} из {num(d.state.seen)} начатых карточек</small></span>
    </div>
    <p>Длинный интервал показывает, что Anki реже назначает повторения этой карточки.</p>
  </section>
}

function ActivityRecords({d,data}:Panel){
  const stats=[
    [Flame,daysLabel(d.streak),'Текущая серия'],
    [Trophy,daysLabel(data.longest),'Лучшая серия'],
    [CalendarCheck,daysLabel(data.days.length),'С занятиями']
  ] as const
  return <div className="surface pg-records">{stats.map(([Icon,value,name])=><div key={name}>
    <Icon size={20}/><b>{value}</b><small>{name}</small>
  </div>)}</div>
}

function Awards({d,data}:Panel){
  const lifetime=sum(data.days)
  const list=[
    [Layers,'Словарь',d.state.seen,'Начато карточек',milestones(d.state.total)],
    [Flame,'Серия',data.longest,'Дней подряд',[3,7,14,21,30,60,90,180,365]],
    [Medal,'Повторение',lifetime.recalled,'Успешных повторений',[10,100,500,1000,5000,10000,20000,30000,50000,100000]],
    [BookOpen,'Грамматика',d.course.solved,'Уроков курса',[1,5,10,20,40,60,80,105]],
    [PenLine,'Практика',lifetime.drills,'Ответов в тренировках',[10,50,100,250,500,1000,2500,5000]],
    [MessagesSquare,'Диалоги',lifetime.dialogues,'Завершено диалогов',[1,5,10,25,50,100,250,500]],
    [Flag,'Чтение',lifetime.reading,'Прочитано текстов',[1,5,10,30,50,100,200,365,500,1000,2000]],
    [Timer,'Время',Math.floor(lifetime.ms/3600000),'Часов на карточки',[1,5,10,25,50,100,150,200,300,500,1000]]
  ] as const
  const icons=[Layers,Flame,Trophy,BookOpen,Flag,MessagesSquare]
  return <>
    <section className="surface pg-box">
      <h2>Личные рубежи</h2>
      <p>Открой направление, чтобы увидеть все отметки.</p>
      <div className="pg-goals">{list.map(([Icon,name,n,description,steps],i)=>{
        const earned=steps.filter(x=>x<=n)
        const target=steps.find(x=>x>n)
        const reached=earned.at(-1)
        return <details key={name}>
          <summary>
            <span className={'pg-badge shade-'+i}><Icon size={24}/></span>
            <span><strong>{name}</strong>
              <small>{description} · {num(n)}</small>
              <span className="pg-goal-line"><i style={{width:(target?100*n/target:100)+'%'}}/></span>
            </span>
            <span className="pg-target">{target?num(target):'Готово'}<ChevronRight size={15}/></span>
          </summary>
          <p>{target?'До следующей отметки осталось '+num(target-n)+'.':'Все отметки достигнуты.'}
            {reached?' Последняя достигнутая отметка — '+num(reached)+'.':''}</p>
          <div className="pg-steps">{steps.map(step=><span key={step} data-earned={step<=n}>{step<=n&&<Award size={14}/>}{num(step)}</span>)}</div>
        </details>
      })}</div>
    </section>
    <section className="surface pg-box">
      <h2>Первые достижения</h2>
      <div className="pg-medals">{d.badges.map(([name,done],i)=>{
        const Icon=icons[i]||Trophy
        return <div key={name} data-earned={done}><span><Icon/></span>{name}<small>{done?'Получено':'Впереди'}</small></div>
      })}</div>
      <p>Уже полученные значки сохраняются и после перерыва.</p>
    </section>
  </>
}

export function Progress({d,go,initData}:Props){
  const [tab,open]=useState(0)
  const [request,refresh]=useState(0)
  const [history,set]=useState<History>()
  const [error,fail]=useState('')
  useEffect(()=>{
    const controller=new AbortController()
    const timer=window.setTimeout(()=>controller.abort(),20000)
    let active=true
    async function load(){
      try{
        const res=await fetch('/api/progress',{headers:{'X-Telegram-Init-Data':initData},signal:controller.signal})
        if(!res.ok)throw new Error(String(res.status))
        const data=await res.json()
        if(active)set(data)
      }catch(e){
        if(active)fail(e instanceof Error&&e.message==='401'?'Открой приложение заново в Telegram.':'Не удалось загрузить прогресс.')
      }finally{window.clearTimeout(timer)}
    }
    fail('')
    void load()
    return ()=>{active=false;window.clearTimeout(timer);controller.abort()}
  },[initData,request,d])
  function show(index:number){
    open(index)
    window.scrollTo(0,0)
  }
  if(error)return <div className="message" role="alert">{error}<button onClick={()=>refresh(request+1)}>Повторить</button></div>
  if(!history)return <div className="surface pg-loading" role="status">Считаем прогресс…</div>
  const data=history
  return <div className="pg">
    <div className="pg-switch pg-menu" role="group" aria-label="Раздел прогресса">
      {tabs.map((name,i)=><button key={name} type="button" aria-pressed={i===tab} onClick={()=>show(i)}>{name}</button>)}
    </div>
    {tab===0&&<>
      <Journey d={d} data={data} calendar={()=>show(1)} known={()=>go('library','known')}/>
      <Trends data={data} go={go}/>
      <button className="surface pg-friends" onClick={()=>go('friends')}>
        <Users size={23}/><span>Друзья<small>Сравнить прогресс за разные периоды</small></span><ChevronRight size={18}/>
      </button>
      <Memory d={d} data={data}/>
      <Forecast data={data}/>
      <section className="surface pg-box pg-more">
        <h2>Грамматика и тренировки</h2>
        <button className="pg-link-row" onClick={()=>go('course')}>Курс грамматики<b>{d.course.solved} из {d.course.total}</b><ChevronRight size={16}/></button>
        <button className="pg-link-row" onClick={()=>go('grammar')}>Короткие уроки<b>{d.grammar.solved} из {d.grammar.total}</b><ChevronRight size={16}/></button>
        <button className="pg-link-row" onClick={()=>go('drills')}>Тренировка слов сегодня<ChevronRight size={16}/></button>
        {d.drills.modes.length?d.drills.modes.map(m=><div className="line" key={m.name}>
          <span>{m.name}</span><b>{m.correct} из {m.attempts}</b></div>):<p>Здесь появятся результаты по каждому режиму.</p>}
      </section>
      <p className="pg-note">В чате отправь /week для отчёта за неделю. Включить отчёт по воскресеньям — /weekly on, отключить — /weekly off.</p>
    </>}
    {tab===1&&<>
      <ActivityCalendar key={data.day} day={data.day} days={data.days}/>
      <ActivityRecords data={data} d={d}/>
      <p className="pg-note">{data.days.length>0?'Первое занятие · '+label(data.days[0].day,'full')+'. ':''}Учебный день начинается в 04:00 по Москве.</p>
    </>}
    {tab===2&&<Awards data={data} d={d}/>}
  </div>
}
