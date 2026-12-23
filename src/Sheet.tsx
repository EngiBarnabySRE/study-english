import {useState} from 'react'
import {ChevronDown,ScrollText} from 'lucide-react'
import {Piece,type Theory} from './LessonTheory'
import './sheets.css'

export type SheetData={key:string,code:string,level:string,title:string,focus:string,unit:string,sections:Theory['sections']}
export type Api=(body:object)=>Promise<any>

/** The map of forms and the steps. The worked phrases come last, so a quick look may do without them. */
export function SheetBody({sheet,brief=false}:{sheet:SheetData,brief?:boolean}){
  return <>{(brief?sheet.sections.slice(0,2):sheet.sections).map(s=><section key={s.title} className={brief?'cs-part':'surface lt-section'}>
    <h2>{s.title}</h2>
    {s.blocks.map((b,i)=><Piece key={i} block={b}/>)}
  </section>)}</>
}

/** The sheet of one topic right where it is needed. It is loaded at the first look. */
export function SheetPeek({topic,api}:{topic:string,api:Api}){
  const [sheet,load]=useState<SheetData>()
  const [failed,fail]=useState(false)
  async function look(open:boolean){
    if(!open||sheet)return
    fail(false)
    try{load((await api({action:'sheet',key:topic})).sheet)}catch{fail(true)}
  }
  return <details className="cs-peek" onToggle={e=>void look(e.currentTarget.open)}>
    <summary><ScrollText size={18}/>Шпаргалка темы<ChevronDown size={18}/></summary>
    {sheet?<><b className="cs-name">{sheet.title}</b><SheetBody sheet={sheet} brief/></>:
      <p role="status">{failed?'Не удалось загрузить. Закрой и открой ещё раз.':'Открываем…'}</p>}
  </details>
}
