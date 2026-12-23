import type {LessonProgress} from './RememberLesson'

export type Entry={key:string,code:string,level:string,title:string,unit:string,block:string,goal:string,focus:string,
  progress:LessonProgress|null}
export const levels=['A1','A2','B1','B2']
export const serial=(e:{code:string})=>Number(e.code.slice(2))
export const label=(e:{code:string,level:string})=>e.level+' · '+serial(e)

const plain=(s:string)=>s.toLocaleLowerCase().replace(/ё/g,'е')
/** Topics that mention the words of the search, in the order of the course. */
export function found<T extends Entry>(items:T[],search:string):T[]{
  const query=plain(search).trim()
  return query?items.filter(e=>plain([e.title,e.code,e.unit,e.focus].join(' ')).includes(query)):[]
}
