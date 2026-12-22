import {useEffect,useState} from 'react'
import {ArrowRight,Check,CircleHelp} from 'lucide-react'
import {cardCount} from './Library'
import './welcome.css'
import { fetchAgain } from './net'

export type Level='A1'|'A2'|'B1'|'B2'|'C1'|'C2'
type Info={start:Level|null, levels:{level:Level,count:number,examples:string[]}[]}
type Props={initData:string, busy:boolean, first:boolean, choose:(level:Level)=>void, guide:()=>void}

export function StartLevel({initData,busy,first,choose,guide}:Props){
  const [info,load]=useState<Info>()
  const [failed,fail]=useState(false)
  const [picked,pick]=useState<Level>()
  useEffect(()=>{
    if(failed)return
    const stop=new AbortController()
    fetchAgain('/api/vocabulary/start',{headers:{'X-Telegram-Init-Data':initData},signal:stop.signal})
      .then(res=>{if(!res.ok)throw new Error();return res.json()})
      .then((data:Info)=>{load(data);pick(data.start??'A1')})
      .catch(()=>{if(!stop.signal.aborted)fail(true)})
    return ()=>stop.abort()
  },[failed,initData])
  if(failed)return <div className="message" role="alert">Не удалось загрузить уровни.<button onClick={()=>fail(false)}>Обновить</button></div>
  if(!info||!picked)return <p className="empty" role="status">Загружаем уровни…</p>
  const place=info.levels.findIndex(l=>l.level===picked)
  const same=info.start===picked
  const skippedCount=info.levels.slice(0,place).reduce((n,l)=>n+l.count,0)
  return <div className="st">
    <h2>С какого уровня начнём?</h2>
    <p>Посмотри на примеры. Если почти все слова знакомы, выбирай уровень выше. Пролистывать простые карточки не придётся.</p>
    <div className="st-levels" role="group" aria-label="Начальный уровень">
      {info.levels.map((l,i)=>{
        const below=info.levels.slice(0,i)
        const skipped=below.length>1?below[0].level+'–'+below[below.length-1].level:below[0]?.level
        return <button type="button" className="surface" key={l.level} disabled={busy}
          aria-pressed={picked===l.level} onClick={()=>pick(l.level)}>
          <b>{l.level}</b>
          <span>{skipped?'Пропустить '+skipped:'С самого начала'}
            <small lang="en">{l.examples.slice(0,3).join(', ')}</small></span>
          {picked===l.level?<Check size={20} strokeWidth={3}/>:<i/>}
        </button>
      })}
    </div>
    <p className="st-note">Слова идут от частых к редким. Уровень можно сменить в настройках: пропущенные слова вернутся, а начатые и сохранённые в свои наборы останутся на месте.</p>
    {first&&<button className="link st-guide" onClick={guide}><CircleHelp size={17}/>Что есть в приложении</button>}
    <div className="actions">
      <p className="st-count" aria-live="polite">{place?'В «Уже знаю» '+(skippedCount%10===1&&skippedCount%100!==11?'уйдёт ':'уйдут ')+cardCount(skippedCount)
        :'Начнём с самых простых слов'}</p>
      <button className="primary" disabled={busy||(same&&!first)} onClick={()=>choose(picked)}>
        {same&&!first?'Сейчас выбран '+picked:busy?'Готовим слова…':'Начать с '+picked}{!(same&&!first)&&<ArrowRight size={19}/>}
      </button>
    </div>
  </div>
}
