import {useState} from 'react'
import {ArrowRight,BookOpen,Check,ChevronDown,Lightbulb,RotateCcw} from 'lucide-react'

type Example={label:string,english:string,ru:string,note:string}
type Panel={title:string,rule:string,detail:string,examples:Example[]}
export type Content={scene:string,setup:string,panels:Panel[],title:string,code:string,key:string,focus:string}

function English({phrase}:{phrase:string}){
  const [start,focus,end]=phrase.split(/[\[\]]/)
  return <span lang="en">{start}<em>{focus}</em>{end}</span>
}

function MiniTest({panel,seed}:{panel:Panel,seed:number}){
  const [picked,choose]=useState<number>()
  const [flip,swap]=useState(false)
  const answer=(seed+Number(flip))%2
  const model=panel.examples[answer]
  const options=seed%3?[1,0]:[0,1]
  const sameMeaning=panel.examples[0].ru===panel.examples[1].ru
  return <section className="surface rl-check">
    <div className="rl-kicker">Проверь себя</div>
    <h3>{model.ru}</h3>
    <p>{sameMeaning?'Выбери вариант «'+model.label+'».':'Какой вариант передаёт этот смысл?'}</p>
    <div className="options">
      {options.map((k,i)=><button disabled={picked===answer} key={k} lang="en"
        className={picked===k?(picked===answer?'right':'wrong'):''}
        onClick={()=>choose(k)}>
        <span>{i?'B':'A'}</span>{panel.examples[k].english.replace(/[\[\]]/g,'')}
        {k===picked&&(picked===answer?<Check size={17}/>:<RotateCcw size={17}/>)}
      </button>)}
    </div>
    {picked!=null&&<div className="rl-check-note" role="status">
      <strong>{picked===answer?'Верно':'Попробуй ещё раз'}</strong>
      {picked!==answer&&!sameMeaning&&<>Ты выбрал «{panel.examples[picked].ru}» </>}
      {panel.examples[picked].note}
    </div>}
    {picked===answer&&<button className="link cg-other" onClick={()=>{swap(!flip);choose(undefined)}}>
      Сравнить со второй фразой<RotateCcw size={15}/></button>}
  </section>
}

export function CourseGuide({content:c,page,next,start,busy,label}:{
  content:Content,page:0|1,next:()=>void,start:()=>void,busy:boolean,label:string
}){
  const [variant,set]=useState(0)
  const panel=c.panels[page]
  const selected=panel.examples[variant]
  return <>
    {page===0&&<section className="rl-scene cg-context">
      <div><span><BookOpen size={16}/>{c.scene}</span>
        <h2>{c.title}</h2>
        <p>{c.setup}</p></div>
    </section>}
    <section className="surface rl-model cg-model">
      <h3>{panel.title}</h3><p>{panel.rule}</p>
      <div className="rl-switch" role="group" aria-label="Сравни варианты">
        {panel.examples.map((x,i)=><button key={i} aria-pressed={i===variant}
          onClick={()=>set(i)}>{x.label}</button>)}
      </div>
      <div aria-live="polite">
        <div className="rl-english"><English phrase={selected.english}/></div>
        <p>{selected.ru}</p>
        <p className="rl-copy">{selected.note}</p>
      </div>
      <details><summary><Lightbulb size={17}/>Объясни подробнее<ChevronDown size={18}/></summary>
        <p>{panel.detail}</p>
        <div className="paired">
          {panel.examples.map((ex,i)=><div key={i}><English phrase={ex.english}/><p>{ex.ru}</p></div>)}
        </div>
      </details>
    </section>
    <MiniTest panel={panel} seed={Number(c.code.slice(2))+page}/>
    <div className="actions rl-actions">
      <button className="primary" disabled={busy} onClick={page===0?next:start}>
        {page===0?'Дальше · Второй разбор':label}<ArrowRight size={19}/>
      </button>
      {page===0&&<button className="link" onClick={start} disabled={busy}>{label}</button>}
    </div>
  </>
}
