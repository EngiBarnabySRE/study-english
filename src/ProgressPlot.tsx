import {useId,useMemo,useState} from 'react'
import {ArrowDownRight,ArrowUpRight,CalendarClock,ChevronRight,Minus} from 'lucide-react'
import type {Course} from './Today'
import {type History,type Metric,type Size,daysLabel,label,num,percentage,quantity,range,series,shift,show,tick,value} from './progressData'

const metrics:Record<Metric,string>={added:'Новые',words:'Ответы',recall:'Вспомнил',time:'Время'}
const units:Record<Metric,string>={added:'Начато карточек',words:'Ответы на карточки',recall:'Успешные повторения',time:'Время на карточки'}
const sizes:Size[]=[7,30,90,0]
type Point={x:number,y:number}
function line(points:Point[]){
  // Horizontal tangents at sample points keep the curve within its endpoints.
  return points.map((p,i)=>{
    if(!i)return 'M'+p.x+' '+p.y
    const prev=points[i-1],dx=(p.x-prev.x)*.38
    return 'C'+(prev.x+dx)+' '+prev.y+' '+(p.x-dx)+' '+p.y+' '+p.x+' '+p.y
  }).join(' ')
}

function Plot({points,captions,selected,select,description,unit,metric}:{
  points:(number|null)[],captions:string[],selected:number,select:(i:number)=>void,description:string,unit:string,metric:Metric
}){
  const id=useId().replace(/:/g,'')
  const raw=Math.max(1,...points.map(x=>x??0))
  const floor=metric==='recall'?Math.max(0,Math.min(80,10*Math.floor((Math.min(...points.map(x=>x??100))-5)/10))):0
  const step=metric==='time'?(raw>3600000?3600000:60000):1
  const max=metric==='recall'?100:Math.ceil(raw/(2*step))*2*step
  const scale=(n:number)=>metric==='time'?num(n/step)+(step===60000?'м':'ч'):show(n,metric)
  const direct=points.length===7&&raw<10000&&(metric==='added'||metric==='words')
  const x=(i:number)=>points.length===1?150:6+288*i/(points.length-1)
  const y=(v:number)=>106-(direct?78:90)*((v-floor)/(max-floor))
  const paths:Point[][]=[]
  // No line across a day on which retention could not be measured.
  points.forEach((v,i)=>{
    if(v===null)return
    if(!i||points[i-1]===null)paths.push([])
    paths[paths.length-1].push({x:x(i),y:y(v)})
  })
  const ticks=points.length===1?[0]:captions.length<=7&&captions.every(c=>c.length<=3)?captions.map((_,i)=>i):
    Array.from(new Set([0,Math.floor((points.length-1)/2),points.length-1]))
  const point=points[selected]
  const active=x(selected)
  return <div className={'pg-plot'+(direct?' pg-direct':'')}>
    {!direct&&[max,(max+floor)/2,floor].map(n=>
      <span key={n} className="pg-y" style={{top:y(n)/1.18+'%'}} aria-hidden="true">{scale(n)}</span>)}
    <svg role="img" aria-label={unit} viewBox="0 0 300 118" preserveAspectRatio="none">
      <defs><linearGradient id={id} x2="0%" y2="100%">
        <stop stopColor="currentColor" stopOpacity=".38"/><stop offset="1" stopColor="currentColor" stopOpacity=".02"/>
      </linearGradient></defs>
      {[max,(max+floor)/2,floor].map(n=><line key={n} x1="4" x2="296" y1={y(n)} y2={y(n)} className="pg-grid-line"/>)}
      {paths.map((path,i)=>{
        const stroke=line(path)
        return <g key={i}>
          <path fill={'url(#'+id+')'} d={stroke+' L'+path[path.length-1].x+' 106 L'+path[0].x+' 106 Z'}/>
          <path d={stroke} fill="none" stroke="currentColor" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke"/>
        </g>
      })}
      <line x1={active} x2={active} y1={direct?y(point??0):9} y2={107} stroke="currentColor" strokeOpacity=".65" strokeDasharray="3 3"/>
    </svg>
    {points.map((p,i)=>p!==null&&(points.length<=9||i===selected||points[i-1]==null&&points[i+1]==null)&&
      <span key={i} className={'pg-point'+(selected===i?' picked':'')} style={{left:x(i)/3+'%',top:y(p)/1.18+'%'}}/>)}
    {direct&&points.map((p,i)=><span key={i} aria-hidden="true" className={'pg-datum'+(i===selected?' picked':'')}
      style={{left:x(i)/3+'%',top:y(p??0)/1.18+'%'}}>{num(p??0)}</span>)}
    {points.length>1&&<input type="range" aria-label={unit+' по датам'} min={0} max={points.length-1}
      value={selected} aria-valuetext={description} onChange={e=>select(e.currentTarget.valueAsNumber)}/>}
    <div className="pg-axis">{ticks.map(i=><span key={i} className={selected===i?'picked':''}>{captions[i]}</span>)}</div>
  </div>
}

type Go=(where:Course)=>void
export function Trends({data,go}:{data:History,go:Go}){
  const [span,setSpan]=useState<Size>(7)
  const [metric,change]=useState<Metric>(()=>{
    const week=shift(data.day,-6)
    const recent=data.days.filter(d=>d.day>=week)
    return !recent.some(d=>d.added)&&recent.some(d=>d.words)?'words':'added'
  })
  const [index,pick]=useState<number>()
  const {day}=data
  const {first,bins,items,total,prior,monthly,months}=useMemo(()=>series(data,span),[data,span])
  const points=bins.map(b=>value(b.record,metric))
  const best=points.reduce<number>((winner,v,i)=>(v??-1)>(points[winner]??-1)?i:winner,0)
  const at=index!==undefined&&index<bins.length?index:best
  const current=value(total,metric)
  const past=prior?value(prior,metric):null
  const diff=current!==null&&past!==null?current-past:null
  const arrow=diff===null?null:diff>0?<ArrowUpRight/>:diff<0?<ArrowDownRight/>:<Minus/>
  const diffLabel=diff===null?'':(diff>0?'+':diff<0?'−':'')+(metric==='recall'?percentage(Math.abs(diff))+' п. п.':show(Math.abs(diff),metric,true))
  const caption=range(bins[at])
  const text=show(points[at],metric)
  const record=bins[at].record
  const highlight=metric==='recall'&&record.reviews?num(record.recalled)+' из '+num(record.reviews)+' · '+text:text
  const unit=units[metric]
  const prev='предыдущие '+span+' дней'
  const group=monthly?months===12?'годам':months===3?'кварталам':'месяцам':span===90?'неделям':'дням'
  const areas=[
    ['Карточки','cards',total.words],
    ['Грамматика','course',total.grammar],
    ['Тренировка слов','drills',total.drills],
    ['Тексты','reading',total.reading],
    ['Диалоги','dialogues',total.dialogues]
  ] as const
  return <section className="surface pg-box pg-trends" data-metric={metric}>
    <div className="line"><h2>Динамика</h2><small>{label(first)} – {label(day,span?'day':'full')}</small></div>
    <div className="pg-switch pg-period" role="group" aria-label="Период">
      {sizes.map(n=><button type="button" key={n} aria-pressed={n===span} onClick={()=>{setSpan(n);pick(undefined)}}>{n?daysLabel(n):'Всё время'}</button>)}
    </div>
    <div role="group" className="pg-metrics" aria-label="Показатель">
      {(Object.keys(metrics) as Metric[]).map(k=><button type="button" key={k} aria-pressed={k===metric}
        onClick={()=>{change(k);pick(undefined)}}>
        <span>{metrics[k]}</span><b>{show(value(total,k),k,true)}</b>
      </button>)}
    </div>
    <div className="pg-trend-heading">
      <strong>{unit} по {group}</strong>
      {diff!==null&&<span title={'Сравнение за '+prev}>{arrow}{diffLabel}</span>}
    </div>
    {current===null||(!current&&metric!=='recall')?<div className="pg-plot-empty">
      <p>{metric==='recall'?'За этот период ещё не было обычных повторений.':
        metric==='added'&&total.words?'За этот период ты повторял знакомые карточки. Новых пока нет.':'В этом периоде пока нет данных.'}</p>
      <button type="button" onClick={()=>go('cards')}>К карточкам<ChevronRight size={17}/></button>
    </div>:<>
      <Plot points={points} captions={bins.map(b=>tick(b,span,monthly,months))} selected={at} select={pick}
        description={caption+' · '+highlight} unit={unit} metric={metric}/>
      <div className="pg-focus" role="status">
        <span>{at===best&&index===undefined&&points.length>1?'Пик · ':''}{caption}</span><b>{highlight}</b>
      </div>
    </>}
    {diff!==null&&<p className="pg-compare">За {prev} · {show(past,metric)}</p>}
    {points.length>1&&current!==null&&(current>0||metric==='recall')&&index===undefined&&
      <p>Проведи по графику, чтобы посмотреть другие даты.</p>}
    {metric==='recall'&&<p>Учитываем только обычные повторения. «Трудно» означает, что ответ удалось вспомнить.</p>}
    {metric==='time'&&<p>Время ответов по таймеру Anki. Время грамматики и чтения сюда не входит.</p>}
    {metric==='added'&&<p>Для каждой карточки считаем только первый ответ.</p>}
    <details className="pg-extra"><summary>Все занятия · {daysLabel(items.length)}<ChevronRight size={17}/></summary>
      {areas.map(([name,to,n])=><button className="pg-link-row" key={to} onClick={()=>go(to)}>
        {name}<b>{num(n)}</b><ChevronRight size={16}/>
      </button>)}
      <p>Отдельно считаем ответы на карточки и упражнения, прочитанные тексты и завершённые диалоги.</p>
    </details>
  </section>
}

export function Forecast({data}:{data:History}){
  const [length,setLength]=useState(7)
  const [chosen,set]=useState<number>()
  const values=data.forecast.slice(0,length)
  const peak=Math.max(...values)
  const top=values.indexOf(peak)
  const index=chosen??top
  const total=values.reduce((t,x)=>t+x,0)
  const day=(i:number)=>shift(data.day,i+1)
  const detail=label(day(index),'long')+' · '+quantity(values[index],'карточка','карточки','карточек')
  return <section className="surface pg-box pg-future">
    <div className="line"><h2>Повторения</h2>
      <div className="pg-switch" role="group" aria-label="Прогноз">
        {[7,30].map(n=><button key={n} aria-pressed={length===n} onClick={()=>{setLength(n);set(undefined)}}>{daysLabel(n)}</button>)}
      </div>
    </div>
    {total>0?<><p>На {daysLabel(length)} вперёд · <b>{quantity(total,'карточка','карточки','карточек')}</b></p>
      <div className="pg-columns" data-size={length}>
        {values.map((n,i)=><div key={i} className={i===index?'chosen':''}>
          {length===7&&<b>{n}</b>}
          <i style={{height:n?Math.max(n/peak*76,2):0}}/>
          {length===7&&<small>{label(day(i),'week')}</small>}
        </div>)}
        <input type="range" min={0} max={length-1} value={index} aria-label="Дата повторений" aria-valuetext={detail}
          onChange={e=>set(e.currentTarget.valueAsNumber)}/>
      </div>
      {length===30&&<div className="line"><small>{label(day(0))}</small><small>{label(day(14))}</small><small>{label(day(29))}</small></div>}
      <div className="pg-focus" role="status"><span>{index===top?'Пик · ':''}{label(day(index),'long')}</span>
        <b>{quantity(values[index],'карточка','карточки','карточек')}</b></div>
      <p>Завтра · {num(values[0])}. Новые ответы могут изменить прогноз.</p>
    </>:<p className="pg-empty-note"><CalendarClock size={20}/>На следующие {daysLabel(length)} повторений пока нет.</p>}
  </section>
}
