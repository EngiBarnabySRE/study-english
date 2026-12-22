import {useState} from 'react'
import {ArrowRight,BookOpen,Check,ChevronDown,Lightbulb,RotateCcw} from 'lucide-react'
import {English,type Theory} from './LessonTheory'
import {Speak} from './Speak'

type Example={label:string,english:string,ru:string,note:string}
type Panel={title:string,rule:string,detail:string,examples:Example[]}
export type Content={scene:string,setup:string,panels:Panel[],title:string,code:string,key:string,focus:string,theory?:Theory}

/** The question comes first. The rule and both notes appear once it is answered. */
function Comparison({panel,seed,revealed}:{panel:Panel,seed:number,revealed:boolean}){
  const [picked,choose]=useState<number>()
  const [open,reveal]=useState(revealed)
  const answer=seed%2
  const model=panel.examples[answer]
  const options=seed%3?[1,0]:[0,1]
  const sameMeaning=panel.examples[0].ru===panel.examples[1].ru
  const solved=picked===answer
  return <section className="surface rl-check cg-compare">
    <div className="rl-kicker">{panel.title}</div>
    <h3>{model.ru}</h3>
    <p>{sameMeaning?'Выбери вариант «'+model.label+'».':'Какой вариант передаёт этот смысл?'}</p>
    <div className="options">
      {options.map((k,i)=><button disabled={solved} key={k} lang="en"
        className={picked===k?(solved?'right':'wrong'):''}
        onClick={()=>{choose(k);if(k===answer)reveal(true)}}>
        <span>{i?'B':'A'}</span>{panel.examples[k].english.replace(/[\[\]]/g,'')}
        {k===picked&&(solved?<Check size={17}/>:<RotateCcw size={17}/>)}
      </button>)}
    </div>
    <div role="status">
      {picked!=null&&<div className="rl-check-note">
        <strong>{solved?'Верно':'Попробуй ещё раз'}</strong>
        {!solved&&!open&&<>{!sameMeaning&&<>Ты выбрал «{panel.examples[picked].ru}» </>}{panel.examples[picked].note}</>}
      </div>}
    </div>
    {open?<div className="cg-why">
      <p className="rl-copy">{panel.rule}</p>
      <div className="paired">
        {panel.examples.map((x,i)=><div key={i}>
          <small>{x.label}</small>
          <Speak text={x.english}/>
          <English phrase={x.english}/>
          <p>{x.ru}</p>
          <p className="cg-note">{x.note}</p>
        </div>)}
      </div>
      <details><summary><Lightbulb size={17}/>Объясни подробнее<ChevronDown size={18}/></summary>
        <p>{panel.detail}</p>
      </details>
    </div>:<button className="link cg-other" onClick={()=>reveal(true)}>Показать объяснение</button>}
  </section>
}

export function CourseGuide({content:c,start,busy,label,revealed}:{
  content:Content,start:()=>void,busy:boolean,label:string,revealed:boolean
}){
  return <>
    <section className="rl-scene cg-context">
      <div><span><BookOpen size={16}/>{c.scene}</span>
        <h2>{c.title}</h2>
        <p>{c.setup}</p></div>
    </section>
    {c.panels.map((panel,i)=><Comparison key={i} panel={panel} seed={Number(c.code.slice(2))+i} revealed={revealed}/>)}
    <div className="actions rl-actions">
      <button className="primary" disabled={busy} onClick={start}>{label}<ArrowRight size={19}/></button>
    </div>
  </>
}
