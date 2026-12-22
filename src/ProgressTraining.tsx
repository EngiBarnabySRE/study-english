import {useMemo,useState} from 'react'
import {ChevronRight,PenLine} from 'lucide-react'
import {type History,type Size,daysLabel,label,num,quantity,range,series,tick} from './progressData'

const sizes:Size[]=[7,30,90,0]
const skills=[[1,'Узнать','выбрать из вариантов, найти пару'],[2,'Вспомнить с опорой','собрать из букв, подобрать к фразе'],
  [3,'Написать без подсказок','по переводу, в пропуск, под диктовку']] as const
const stages=['Узнаю','Вспоминаю','Пишу']
type Count=[attempts:number,correct:number]
const add=(rows:readonly (readonly [string,number,number])[]):Count=>
  rows.reduce<Count>((t,[,attempts,correct])=>[t[0]+attempts,t[1]+correct],[0,0])
const percent=([attempts,correct]:Count)=>Math.round(100*correct/attempts)+'%'

function Skill({name,note,count}:{name:string,note?:string,count:Count}){
  return <div className="pg-skill">
    <div><span>{name}</span><b>{count[0]?percent(count):'—'}<small>{num(count[1])} из {num(count[0])}</small></b></div>
    <span className="pg-goal-line"><i style={{width:count[0]?percent(count):0}}/></span>
    {note&&<small>{note}</small>}
  </div>
}

/** Training of words: what was recognised, recalled and written, by date and by kind of exercise. */
export function TrainingStats({data,open}:{data:History,open:()=>void}){
  const {modes,words,firm}=data.training
  const [span,setSpan]=useState<Size>(7)
  const [chosen,pick]=useState<number>()
  const {first,bins,monthly,months}=useMemo(()=>series({day:data.day,days:data.days.filter(d=>d.drills)},span),[data,span])
  const recent=modes.map(m=>({...m,days:m.days.filter(([day])=>day>=first)})).filter(m=>m.days.length)
  const all=recent.flatMap(m=>m.days)
  const total=add(all)
  const written=add(recent.filter(m=>m.memory).flatMap(m=>m.days))[1]
  const columns=bins.map(b=>add(all.filter(([day])=>day>=b.start&&day<=b.end)))
  const peak=Math.max(1,...columns.map(([n])=>n))
  const best=columns.reduce((top,[n],i)=>n>columns[top][0]?i:top,0)
  const at=chosen!==undefined&&chosen<bins.length?chosen:best
  const caption=range(bins[at])
  const result=columns[at][0]?'Верно '+num(columns[at][1])+' из '+num(columns[at][0]):'Без тренировки'
  const wide=bins.length<=7
  const name=(i:number)=>tick(bins[i],span,monthly,months)
  const marks=[0,Math.floor((bins.length-1)/2),bins.length-1]
  return <section className="surface pg-box pg-training">
    <div className="line"><h2>Тренировка слов</h2><small>{label(first)} – {label(data.day,span?'day':'full')}</small></div>
    <div className="pg-switch pg-period" role="group" aria-label="Период тренировки">
      {sizes.map(n=><button type="button" key={n} aria-pressed={n===span} onClick={()=>{setSpan(n);pick(undefined)}}>{n?daysLabel(n):'Всё время'}</button>)}
    </div>
    {total[0]?<>
      <dl className="pg-sums">
        <div><dt>Ответов</dt><dd>{num(total[0])}</dd></div>
        <div><dt>Верно</dt><dd>{percent(total)}</dd></div>
        <div><dt>Написано по памяти</dt><dd>{num(written)}</dd></div>
      </dl>
      <p className="pg-legend" aria-hidden="true"><span><i/>Верно</span><span><i className="wrong"/>Ошибки</span></p>
      <div className="pg-columns">
        {columns.map(([n,right],i)=><div key={i} className={i===at?'chosen':''}>
          {wide&&n>0&&<b>{num(n)}</b>}
          {n>right&&<i className="wrong" style={{height:Math.max((n-right)/peak*76,2)}}/>}
          {right>0&&<i style={{height:Math.max(right/peak*76,2)}}/>}
          {wide&&<small>{name(i)}</small>}
        </div>)}
        {columns.length>1&&<input type="range" min={0} max={columns.length-1} value={at} aria-label="Дата тренировки"
          aria-valuetext={caption+' · '+result} onChange={e=>pick(e.currentTarget.valueAsNumber)}/>}
      </div>
      {!wide&&<div className="pg-axis">{marks.map(i=><span key={i} className={i===at?'picked':''}>{name(i)}</span>)}</div>}
      <div className="pg-focus" role="status"><span>{at===best&&chosen===undefined&&columns.length>1?'Пик · ':''}{caption}</span><b>{result}</b></div>
      <h3>Узнать и написать</h3>
      <p>Это разные навыки. Обычно узнавать слово легче, чем написать его самостоятельно.</p>
      {skills.map(([level,name,note])=><Skill key={level} name={name} note={note}
        count={add(recent.filter(m=>m.level===level).flatMap(m=>m.days))}/>)}
      <details className="pg-extra"><summary>По видам заданий<ChevronRight size={17}/></summary>
        {recent.map(m=><Skill key={m.name} name={m.name} count={add(m.days)}/>)}
      </details>
    </>:<p>{modes.length?'За этот период тренировок не было.':'Здесь появятся результаты: сколько слов удалось узнать, вспомнить и написать.'}</p>}
    {firm[0]>0&&<>
      <h3>Слова с карточек</h3>
      <p>Ты хорошо узнаёшь {quantity(firm[0],'слово','слова','слов')}. Их карточки возвращаются раз в неделю или реже.</p>
      <div className="pg-skill"><div><span>Уже получилось написать</span><b>{num(firm[1])} из {num(firm[0])}</b></div>
        <span className="pg-goal-line"><i style={{width:100*firm[1]/firm[0]+'%'}}/></span></div>
    </>}
    {words.some(Boolean)&&<>
      <h3>Лучший результат по словам</h3>
      <dl className="pg-sums">{stages.map((name,i)=><div key={name}><dt>{name}</dt><dd>{num(words[i])}</dd></div>)}</dl>
    </>}
    <button type="button" className="secondary" onClick={open}><PenLine size={18}/>К тренировке</button>
  </section>
}
