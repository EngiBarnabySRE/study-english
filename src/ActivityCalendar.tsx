import {useMemo, useState} from 'react'
import {CalendarDays, ChevronDown, ChevronLeft, ChevronRight} from 'lucide-react'
import {dateOf, duration, num, type ActivityDay} from './progressData'
import './activity-calendar.css'

const monthName=new Intl.DateTimeFormat('ru',{month:'long',timeZone:'UTC'})
const dateName=new Intl.DateTimeFormat('ru',{day:'numeric',month:'long',year:'numeric',timeZone:'UTC'})
const weekdays=['Пн','Вт','Ср','Чт','Пт','Сб','Вс']
const activity=(d:ActivityDay)=>d.words+d.grammar+d.drills+d.reading+d.dialogues

// The API sends calendar dates, not instants in the device's time zone.
const monthId=(date:string)=>Number(date.slice(0,4))*12+Number(date.slice(5,7))-1
const yearOf=(month:number)=>Math.floor(month/12)
function makeMonth(id:number){
  const year=yearOf(id), m=id%12
  const start=new Date(Date.UTC(year,m,1))
  const name=monthName.format(start)
  const key=start.toISOString().slice(0,7)
  const length=new Date(Date.UTC(year,m+1,0)).getUTCDate()
  return {
    id,key,title:name[0].toUpperCase()+name.slice(1),offset:(start.getUTCDay()+6)%7,
    dates:Array.from({length},(_,i)=>key+'-'+String(i+1).padStart(2,'0'))
  }
}

// Quantiles of active days only. Equal counts always get the same colour.
// Reserve at least one distinct value per remaining band, even with many ties.
function scale(values:number[]){
  const sorted=values.filter(n=>n>0).sort((a,b)=>a-b)
  const unique=[...new Set(sorted)]
  const bands=Math.min(5,unique.length)
  let last=-1
  return Array.from({length:bands},(_,i)=>{
    const target=sorted[Math.ceil((i+1)*sorted.length/bands)-1]
    const end=Math.min(unique.length-bands+i,Math.max(last+1,unique.indexOf(target)))
    const from=last<0?1:unique[last]+1
    last=end
    return {from,to:unique[end],tone:bands===1?3:1+Math.round(i*4/(bands-1))}
  })
}

function DayDetail({date,data}:{date:string,data?:ActivityDay}){
  const rows:[string,string][]=[]
  if(data){
    if(data.words){
      rows.push(['Ответов на карточки',num(data.words)],['Начато карточек',num(data.added)])
      if(data.reviews)rows.push(['Успешных повторений',num(data.recalled)+' из '+num(data.reviews)])
      if(data.ms>0)rows.push(['Время на карточки',duration(data.ms)])
    }
    if(data.grammar)rows.push(['Ответов по грамматике',num(data.grammar)])
    if(data.drills)rows.push(['Ответов в тренировке слов',num(data.drills)])
    if(data.reading)rows.push(['Прочитано текстов',num(data.reading)])
    if(data.dialogues)rows.push(['Завершено диалогов',num(data.dialogues)])
  }
  return <div className="ac-detail" aria-live="polite" aria-atomic="true">
    <h3><time dateTime={date}>{dateName.format(dateOf(date))}</time></h3>
    {rows.length ? <dl>{rows.map(([title,value])=>
      <div key={title}><dt>{title}</dt><dd>{value}</dd></div>)}</dl>
      : <p>За этот день нет записей о занятиях.</p>}
  </div>
}

export function ActivityCalendar({day,days}:{day:string,days:ActivityDay[]}){
  const [selected,select]=useState(day)
  const [annual,setAnnual]=useState(false)
  const {records,bands}=useMemo(()=>({
    records:new Map(days.map(d=>[d.day,d])),
    bands:scale(days.map(activity))
  }),[days])
  const id=monthId(selected), year=yearOf(id)
  const first=monthId(days[0]?.day??day), last=monthId(day)
  const month=makeMonth(id)
  const months=annual?Array.from({length:12},(_,m)=>makeMonth(year*12+m)):[month]
  const total=(iso:string)=>{const data=records.get(iso);return data?activity(data):0}
  function heat(iso:string){
    const count=total(iso)
    return count?bands.find(b=>count<=b.to)?.tone??0:0
  }
  const active=(m:typeof month)=>m.dates.filter(iso=>total(iso)>0).length
  const studied=months.reduce((sum,m)=>sum+active(m),0)
  const length=months.reduce((sum,m)=>sum+m.dates.filter(iso=>iso<=day).length,0)
  function move(next:number){
    if(next===id)return
    if(next===last){select(day);return}
    const target=makeMonth(next)
    select(target.dates.reverse().find(iso=>total(iso)>0)??target.key+'-01')
  }
  function step(direction:number){
    move(Math.max(first,Math.min(last,id+direction*(annual?12:1))))
  }
  const title=annual?String(year):month.title+' '+year
  return <section className="surface pg-box ac" aria-label="Календарь активности">
    <div className="ac-title">
      <h2>Календарь</h2>
      <button type="button" onClick={()=>{select(day);setAnnual(false)}}>
        <CalendarDays size={16} aria-hidden="true"/>Сегодня
      </button>
    </div>
    <div className="ac-mode" role="group" aria-label="Вид календаря">
      <button type="button" aria-pressed={!annual} onClick={()=>setAnnual(false)}>Месяц</button>
      <button type="button" aria-pressed={annual} onClick={()=>setAnnual(true)}>Год</button>
    </div>
    <div className="ac-nav">
      <button type="button" aria-label={annual?'Предыдущий год':'Предыдущий месяц'}
        disabled={annual?year<=yearOf(first):id<=first} onClick={()=>step(-1)}><ChevronLeft size={21}/></button>
      <div aria-live="polite" aria-atomic="true">
        <h3>{title}</h3>
        <small>Дней с занятиями · {studied} из {length}</small>
      </div>
      <button type="button" aria-label={annual?'Следующий год':'Следующий месяц'}
        disabled={annual?year>=yearOf(last):id>=last} onClick={()=>step(1)}><ChevronRight size={21}/></button>
    </div>
    {annual?<div className="ac-year" role="group" aria-label={'Месяцы '+year+' года'}>
      {months.map(m=><button type="button" key={m.key} data-month={m.key}
        aria-label={m.title+' '+year+', дней с занятиями '+active(m)} aria-pressed={m.id===id}
        disabled={m.id<first||m.id>last} onClick={()=>{move(m.id);setAnnual(false)}}>
        <span>{m.title}</span>
        <span className="ac-mini" aria-hidden="true">
          {m.dates.map((iso,i)=><i key={iso} data-level={heat(iso)}
            style={i===0?{gridColumnStart:m.offset+1}:undefined}/>)}
        </span>
      </button>)}
    </div>:<>
      <div className="ac-week" aria-hidden="true">{weekdays.map(d=><span key={d}>{d}</span>)}</div>
      <div className="ac-days" role="group" aria-label={title}>
        {month.dates.map((iso,i)=><button type="button" key={iso} data-date={iso} data-level={heat(iso)}
          style={i===0?{gridColumnStart:month.offset+1}:undefined}
          disabled={iso>day} aria-pressed={selected===iso} aria-current={iso===day?'date':undefined}
          aria-label={dateName.format(dateOf(iso))+(iso>day?'':', действий '+total(iso))}
          onClick={()=>select(iso)}>{i+1}</button>)}
      </div>
    </>}
    <details className="ac-scale">
      <summary>
        {bands.length?<>{bands.length===1?'Без занятий':'Меньше'}
          <span aria-hidden="true"><i data-level={0}/>{bands.map(b=><i key={b.tone} data-level={b.tone}/>)}</span>
          {bands.length===1?'С занятиями':'Больше'}</>:'Как считаем активность'}
        <ChevronDown size={15} aria-hidden="true"/>
      </summary>
      <p>Одно действие — ответ на карточку, задание по грамматике или словам, прочитанный текст или завершённый диалог.</p>
      <p>Чем насыщеннее цвет, тем больше действий за день. Границы зависят от твоих результатов за всё время.</p>
      {bands.length>0&&<div><span><i data-level={0}/>0</span>{bands.map(b=><span key={b.tone}>
        <i data-level={b.tone}/>{b.from===b.to?num(b.to):num(b.from)+'–'+num(b.to)}
      </span>)}</div>}
    </details>
    {!annual&&<DayDetail date={selected} data={records.get(selected)}/>}
  </section>
}
