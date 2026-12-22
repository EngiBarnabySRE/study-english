export type Mode = 'meaning'|'choice'|'pairs'|'listen'|'insert'|'letters'|'nuance'|'build'|
  'reverse'|'gap'|'phrase'|'spell'|'dictation'|'translate'
export type Size = 5|10|20
/** 0 picks the difficulty for each word by its own progress. */
export type Level = 0|1|2|3
export type Setup = {size:Size, level:Level}
export type Progress = {count:number, done:number, steps:number[], percent:number}
export type Card = {
  id:number, word:string, meaning:string, example:string, icon:string|null, ipa:string, level:string|null,
  audio:string|null, exampleAudio:string|null
}
export type Tile = Progress & {key:string, name:string, icon:string|null}
export type ModeInfo = {
  key:Mode, name:string, level:1|2|3, note:string, attempts:number, correct:number, errors:number
}
export type Repeat = {action?:'recall', source?:string, block?:number, level?:Level, mode?:Mode, size?:Size}
export type Question = {
  label:string, done:false, number:number, total:number, score:number, token:string, mode:Mode, name:string, level:1|2|3,
  prompt?:string, sentence?:string, parts?:string[], options?:string[], words?:string[], meanings?:string[],
  translation?:boolean, revealed?:boolean, correct?:boolean, note?:string, answer?:string, audio?:string|null,
  target?:string, example?:string, exampleRu?:string, word?:string, meaning?:string, card?:Card,
  compare?:[string,string][], missed?:number[], key?:number[], pairs?:boolean[]
}
export type Result = {
  label:string, done:true, number:number, total:number, score:number, errors:number, repeat:Repeat,
  words:(Card & {correct:boolean, step:number})[]
}
export type Menu = {
  /** Words recognised well on cards and those of them already written from memory. */
  firm:[number,number],
  active:string, seen:number, errors:number, audio:boolean, today:[number,number], words:[number,number,number],
  sections:{key:string, name:string, items:Tile[]}[], modes:ModeInfo[], session:Question|Result|null
}
export type Section = Tile & {
  blocks:(Progress & {number:number, words:string, level:string|null})[], next:number|null
}
export type Block = Progress & {
  source:string, block:number, name:string, words:(Card & {step:number, known:boolean})[]
}
export const levels = ['По шагам','Легко','Средне','Сложно'] as const
export const stages = ['Новое','Узнаю','Вспоминаю','Пишу'] as const
const plural = new Intl.PluralRules('ru')
export function count(n:number, one:string, few:string, many:string) {
  const form = plural.select(n)
  return n.toLocaleString('ru')+' '+(form==='one'?one:form==='few'?few:many)
}
export const wordCount = (n:number) => count(n,'слово','слова','слов')
