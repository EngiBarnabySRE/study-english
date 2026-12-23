import {useRef} from 'react'
import {ArrowRight,ArrowUp,ChevronDown,List,PenLine} from 'lucide-react'
import {Speak} from './Speak'
import './lesson-theory.css'

export function English({phrase}:{phrase:string}){
  // Keep an ending such as -ing in one piece.
  return <span lang="en" className={phrase.startsWith('-')?'lt-ending':undefined}>{phrase.split(/\[([^\[\]]+)\]/).map((part,i)=>i%2?<em key={i}>{part}</em>:part)}</span>
}

// `English [focus]` and **bold** inside Russian text. The server checks the pairs.
function Rich({text}:{text:string}){
  return <>{text.split(/(`[^`]+`|\*\*[^*]+\*\*)/).map((part,i)=>
    part.startsWith('`')?<English key={i} phrase={part.slice(1,-1)}/>:
    part.startsWith('**')?<b key={i}>{part.slice(2,-2)}</b>:part)}</>
}

type Example={english:string,ru:string,note:string}
type Table={head:string[],rows:string[][]}
type Block=string|Example|Table|{label:string,text:string}|{steps:string[]}
export type Theory={
  sections:{title:string,summary?:boolean,blocks:Block[]}[],
  check:{prompt:string,english:string,note:string}
}

function Grid({head,rows}:Table){
  // Wide tables turn into cards on a phone, so every cell carries its heading.
  return <table className={head.length>3?'lt-table lt-wide':'lt-table'}>
    <thead><tr>{head.map((h,i)=><th key={i} scope="col"><Rich text={h}/></th>)}</tr></thead>
    <tbody>{rows.map((row,i)=><tr key={i}>{row.map((cell,j)=><td key={j}>
      {head.length>3&&j>0&&<small aria-hidden="true"><Rich text={head[j]}/></small>}
      <Rich text={cell}/>
    </td>)}</tr>)}</tbody>
  </table>
}

export function Piece({block:b}:{block:Block}){
  if(typeof b==='string')return <p><Rich text={b}/></p>
  if('rows' in b)return <Grid {...b}/>
  if('steps' in b)return <ol className="lt-steps">{b.steps.map((s,i)=><li key={i}><Rich text={s}/></li>)}</ol>
  if('label' in b)return <div className="lt-callout"><b>{b.label}</b><p><Rich text={b.text}/></p></div>
  return <div className="lt-example">
    <Speak text={b.english}/>
    <English phrase={b.english}/>
    <p>{b.ru}</p>
    <p className="lt-note"><Rich text={b.note}/></p>
  </div>
}

export function LessonTheory({theory:{sections,check},next,busy=false}:{
  theory:Theory,next?:()=>void,busy?:boolean
}){
  const index=useRef<HTMLDetailsElement>(null)
  const headings=useRef<(HTMLHeadingElement|null)[]>([])
  const steps=sections.filter(s=>!s.summary).length
  const stepped=steps<sections.length
  function jump(i:number){
    if(index.current)index.current.open=false
    const target=headings.current[i]
    target?.focus({preventScroll:true})
    target?.scrollIntoView({block:'start'})
  }
  function top(){
    index.current?.querySelector('summary')?.focus({preventScroll:true})
    window.scrollTo(0,0)
  }
  return <article className="lesson-theory">
    <details className="lt-index" ref={index}>
      <summary><List size={18}/>Оглавление<ChevronDown size={18}/></summary>
      {sections.map((s,i)=><button key={i} onClick={()=>jump(i)}>
        <span>{s.summary?'·':i+1}</span>{s.title}
      </button>)}
      <button onClick={()=>jump(sections.length)}><PenLine size={17}/>Самопроверка</button>
    </details>
    {sections.map((s,i)=><section key={i} className="surface lt-section">
      <div className="rl-kicker">{s.summary?'Итог урока':(stepped?'Шаг ':'Раздел ')+(i+1)+' из '+steps}</div>
      <h2 ref={el=>{headings.current[i]=el}} tabIndex={-1}>{s.title}</h2>
      {s.blocks.map((b,j)=><Piece key={j} block={b}/>)}
    </section>)}
    <section className="surface lt-section">
      <div className="rl-kicker">Самопроверка · Без оценки</div>
      <h2 ref={el=>{headings.current[sections.length]=el}} tabIndex={-1}>Попробуй перевести</h2>
      <label>{check.prompt}
        <textarea rows={3} lang="en" placeholder="Твой вариант" autoCorrect="off" spellCheck={false}/>
      </label>
      <details>
        <summary>Сверить с примером<ChevronDown size={18}/></summary>
        <div className="lt-example">
          <Speak text={check.english}/>
          <English phrase={check.english}/>
          <p>{check.note}</p>
        </div>
      </details>
    </section>
    <div className="actions rl-actions">
      {next&&<button className="primary" disabled={busy} onClick={next}>Сравнить примеры<ArrowRight size={19}/></button>}
      <button className="link" onClick={top}>К оглавлению<ArrowUp size={17}/></button>
    </div>
  </article>
}
