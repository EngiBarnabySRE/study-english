import {useRef} from 'react'
import {ArrowRight,ArrowUp,ChevronDown,List,PenLine} from 'lucide-react'
import './lesson-theory.css'

export function English({phrase}:{phrase:string}){
  const [start,focus,end]=phrase.split(/[\[\]]/)
  return <span lang="en">{start}<em>{focus}</em>{end}</span>
}

type Example={english:string,ru:string,note:string}
export type Theory={
  sections:{title:string,blocks:(string|Example)[]}[],
  check:{prompt:string,english:string,note:string}
}

export function LessonTheory({theory:{sections,check},next,busy=false}:{
  theory:Theory,next?:()=>void,busy?:boolean
}){
  const index=useRef<HTMLDetailsElement>(null)
  const headings=useRef<(HTMLHeadingElement|null)[]>([])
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
        <span>{i+1}</span>{s.title}
      </button>)}
      <button onClick={()=>jump(sections.length)}><PenLine size={17}/>Самопроверка</button>
    </details>
    {sections.map((s,i)=><section key={i} className="surface lt-section">
      <div className="rl-kicker">Раздел {i+1} из {sections.length}</div>
      <h2 ref={el=>{headings.current[i]=el}} tabIndex={-1}>{s.title}</h2>
      {s.blocks.map((b,j)=>typeof b==='string'?<p key={j}>{b}</p>:
        <div className="lt-example" key={j}>
          <English phrase={b.english}/>
          <p>{b.ru}</p>
          <p className="lt-note">{b.note}</p>
        </div>)}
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
