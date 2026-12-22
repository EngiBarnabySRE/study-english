import {useState} from 'react'
import {BookOpen,CalendarDays,CheckCircle2,ChevronDown,Keyboard,Layers,LockKeyhole,PenLine} from 'lucide-react'
import {daysLabel,label,num,shift} from './progressData'

type Totals={days:number,cards:number,written:number,reading:number,tasks:number}
type Periods=Record<0|30|90,Totals|null>
export type Pair={ref:string,alias:string,mine:boolean,theirs:boolean}
type Peer=Pair&{week:Totals|null,periods?:Periods}
export type Scores={day:string,self:Totals|null,periods:Periods,friends:Peer[]}
export function displayName(item:Pair,friends:Pair[]){
  return friends.some(other=>other.ref!==item.ref&&other.alias===item.alias)?
    item.alias+' · '+item.ref.slice(0,6).toUpperCase():item.alias
}
const metrics=[
  ['days','Дни занятий',CalendarDays],['cards','Ответы на карточки',Layers],
  ['written','Написано по памяти',Keyboard],['reading','Прочитано текстов',BookOpen],['tasks','Задания',PenLine]
] as const

export function Comparison({data,busy,allow}:{
  data:Scores,busy:boolean,allow:(ref:string,consent:boolean)=>void
}){
  const [size,period]=useState<7|30|90|0>(7)
  const [chosen,choose]=useState('')
  const friend=data.friends.find(f=>f.ref===chosen)??data.friends[0]
  const left=size===7?data.self:data.periods[size]
  const right=size===7?friend?.week:friend?.periods?.[size]
  const locked=friend&&size!==7&&!friend.periods
  const first=shift(data.day,1-size)
  const date=size?label(first,first.slice(0,4)===data.day.slice(0,4)?'day':'full')+' – '+label(data.day):'За всю историю занятий'
  return <section className="surface fr-results">
    <div className="line"><h2>{friend?'Сравнение':'Твои итоги'}</h2><small>{date}</small></div>
    <div className="fr-tabs" role="group" aria-label="Период сравнения">
      {([7,30,90,0] as const).map(n=><button key={n} type="button" aria-pressed={size===n}
        onClick={()=>period(n)}>{n?daysLabel(n):'Всё время'}</button>)}
    </div>
    {friend&&<div className="fr-vs">
      <span><i/>Ты</span>
      {data.friends.length>1?<label>
        <select aria-label="С кем сравнить" value={friend.ref} onChange={e=>choose(e.target.value)}>
          {data.friends.map(p=><option key={p.ref} value={p.ref}>{displayName(p,data.friends)}</option>)}
        </select>
        <ChevronDown size={16}/>
      </label>:<span>{friend.alias}<i/></span>}
    </div>}
    {locked?<div className="fr-locked">
      <LockKeyhole size={23}/>
      <h3>Пока доступна неделя</h3>
      <p>{friend.mine?'Ждём, когда друг тоже откроет остальные периоды.':
        friend.theirs?'Друг уже разрешил сравнивать все периоды. Выбери, хочешь ли ты делиться своими итогами.':
        'Для сравнения за 30, 90 дней и всё время нужно согласие обоих.'}</p>
      <p>Будут видны только пять итогов за каждый период. Данные по дням останутся личными.</p>
      <button className={friend.mine?'link':'primary'} disabled={busy} onClick={()=>allow(friend.ref,!friend.mine)}>
        {friend.mine?'Отозвать согласие':'Разрешить все периоды'}</button>
    </div>:!left||(friend&&!right)?<p>Часть данных пока недоступна. Обнови список чуть позже.</p>:
    <div className={friend?'fr-duel':'fr-solo'} aria-live="polite">
      {metrics.map(([k,title,Icon])=>{
        const a=left[k],b=right?.[k]??0
        const max=k==='days'&&size?size:Math.max(a,b,1)
        return <div key={k} className="fr-score">
          <div><b>{num(a)}</b><span><Icon size={15}/>{title}</span>{friend&&<b>{num(b)}</b>}</div>
          {friend&&<div className="fr-bars" aria-hidden="true">
            <span><i style={{width:a/max*100+'%'}}/></span>
            <span><i style={{width:b/max*100+'%'}}/></span>
          </div>}
        </div>
      })}
    </div>}
    {!locked&&friend&&!friend.periods&&<button className="fr-week-only" onClick={()=>period(30)}>
      <LockKeyhole size={15}/>{friend.theirs?'Друг открыл все периоды':friend.mine?'Ждём согласия друга':'Как открыть все периоды'}</button>}
    {friend?.periods&&<span className="fr-shared"><CheckCircle2 size={15}/>Открыты все периоды</span>}
    {data.friends.length>1&&<details className="fr-group">
      <summary>Все друзья · {data.friends.length}<ChevronDown size={16}/></summary>
      <p>Дни&nbsp;· карточки&nbsp;· по&nbsp;памяти&nbsp;· тексты&nbsp;· задания</p>
      {[{ref:'self',name:'Ты',totals:left},...data.friends.map(peer=>({
        ref:peer.ref,name:displayName(peer,data.friends),totals:size===7?peer.week:peer.periods?.[size]
      }))].map(row=><button className="fr-summary" key={row.ref} disabled={row.ref==='self'}
        onClick={()=>{choose(row.ref);window.scrollTo(0,0)}}>
        <b>{row.name}</b>{row.totals?<span>{metrics.map(([k,title])=>
          <span key={k} aria-label={title+' '+num(row.totals![k])}>{num(row.totals![k])}</span>)}</span>:
          <small>{row.totals===undefined?'Только 7 дней':'Нет данных'}</small>}
      </button>)}
    </details>}
    <details className="fr-explain">
      <summary>Как считаем результаты<ChevronDown size={16}/></summary>
      <p>День с любым занятием считается один раз. В ответах на карточки учитываем и новые, и повторные показы, если ты поставил оценку.</p>
      <p>«Написано по памяти» — верные ответы в тренировке слов, где видишь перевод и пишешь слово без вариантов на выбор. Ошибки друг не видит.</p>
      <p>В задания входят ответы по грамматике, вся тренировка слов и завершённые диалоги. Тексты считаем отдельно.</p>
      <p>Период заканчивается сегодня. Учебный день начинается в 04:00 по Москве. В итогах за всё время у каждого своя дата старта.</p>
    </details>
  </section>
}
