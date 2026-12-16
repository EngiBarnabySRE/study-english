import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft, ArrowRight, ChevronRight, CircleCheck, ListChecks, MoveHorizontal, PanelsTopLeft,
  PenLine, RotateCcw, Shuffle, TextCursorInput
} from 'lucide-react'
import './drills.css'

const labels = {
  reverse: ['Обратный перевод', 'Напиши слово или выражение в словарной форме.'],
  gap: ['Пропуск в предложении', 'Вставь слово в нужной форме.'],
  build: ['Собери предложение', 'Нажимай на части по порядку. Ещё одно нажатие вернёт часть вниз.'],
  choice: ['Выбери слово', 'Найди подходящий перевод.'],
  translate: ['Самостоятельный перевод', 'Переведи на английский и сравни свой вариант с примером.']
}
const icons = {reverse: MoveHorizontal, gap: TextCursorInput, build: PanelsTopLeft, choice: ListChecks, translate: PenLine}
type Key = keyof typeof labels
type Question = {
  label:string, done:boolean, number:number, total:number, score:number, errors:number,
  token:string, mode:Key, prompt:string, sentence?:string, parts?:string[], options?:string[],
  translation?:boolean, revealed?:boolean, correct?:boolean, word?:string, target?:string,
  example?:string, meaning?:string
}
type Menu = {
  active:string, seen:number, errors:number, session:Question|null,
  sources:{key:string,name:string,count:number}[],
  modes:{key:Key,name:string,attempts:number,correct:number,errors:number}[]
}
type Props = {initData:string,close:()=>void,initial?:'menu'|'errors'|'quick'}

export function Drills({initData,close,initial='menu'}:Props){
  const [menu,load] = useState<Menu>()
  const [errors,showErrors] = useState(initial==='errors')
  const [source,select] = useState('')
  const [size,setSize] = useState(5)
  const [question,open] = useState<Question>()
  const [draft,write] = useState('')
  const [parts,arrange] = useState<number[]>([])
  const [picked,pick] = useState<number>()
  const [busy,wait] = useState(false)
  const [error,fail] = useState('')
  const lock = useRef(false)

  function reset(){
    arrange([]);write('');pick(undefined);fail('')
  }
  async function request(action?:string, extra:Record<string,unknown>={}){
    if(lock.current)return
    lock.current=true;wait(true);fail('')
    try{
      const res=await fetch('/api/drills',{
        headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'},
        method:action?'POST':'GET',
        body:action?JSON.stringify({action,token:question?.token,...extra}):undefined,
        signal:AbortSignal.timeout(20000)
      })
      const data=await res.json()
      if(!res.ok) throw new Error(typeof data.detail==='string'?data.detail:'Не удалось получить задание.')
      if(action){
        if(question?.token!==data.token)reset()
        open(data)
      }else{
        load(data);open(undefined);reset()
        select(old=>old || (data.active==='all' && data.seen?'seen':data.active))
      }
      window.scrollTo(0,0)
    }catch(e){
      fail(e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Попробуй ещё раз.')
    }finally{lock.current=false;wait(false)}
  }
  useEffect(()=>{ void request(initial==='quick'?'quick':undefined, {resume:true}) },[])
  const goMenu=()=>{showErrors(false);void request()}
  const back=()=>question||errors?goMenu():close()
  const q=question
  const checked=q?.correct!==undefined
  const manual=q?.mode==='translate'
  const hidden=!checked&&!q?.revealed
  const writing=q?.mode==='gap'||q?.mode==='reverse'
  const assembled=parts.map(i=>q?.parts?.[i]).join(' ')
  const answer=()=>request('answer',{answer:q?.mode==='build'?parts:draft})
  return <div className="drills">
    <header>
      <button className="icon" aria-label="Назад" onClick={back} disabled={busy}><ArrowLeft/></button>
      <div className="title"><h1>{q&&!q.done?labels[q.mode][0]:errors?'Повтор ошибок':'Тренировка'}</h1>
        <small>{q?q.label:'Отдельно от расписания Anki'}</small></div>
    </header>
    {error&&<div className="message" role="alert">{error}<button onClick={goMenu}>К режимам</button></div>}
    {!q&&!menu&&busy&&<p role="status">Готовим тренировку…</p>}
    {!q&&menu&&<>
      {menu.session&&<button className="dr-resume" onClick={()=>open(menu.session!)}>
        <span>Продолжить · {menu.session.number} из {menu.session.total}<small>{menu.session.label}</small></span><ChevronRight/>
      </button>}
      {!errors&&<>
        <div className="dr-setup">
          <label>Какие слова тренировать
            <select value={source} disabled={busy} onChange={e=>select(e.target.value)}>
              {menu.seen>0&&<option value="seen">Уже начатые · {menu.seen}</option>}
              {menu.sources.map(s=><option key={s.key} value={s.key}>
                {s.key===menu.active?'Сейчас · ':''}{s.name} · {s.count}
              </option>)}
            </select>
          </label>
          <div className="line"><span>Число заданий</span>
            <div className="dr-toggle">{[5,10].map(n=><button key={n} aria-pressed={n===size} onClick={()=>setSize(n)}>{n}</button>)}</div>
          </div>
          <p>Если карточек меньше, возьмём все подходящие. Выбор здесь не меняет набор в Anki.</p>
        </div>
      </>}
      {errors&&<p>{menu.errors?'Повторяй задания в том режиме, в котором ошибся. Верный ответ убирает задание из списка.':'Ошибок для повтора пока нет.'}</p>}
      {(!errors||menu.errors>0)&&<div className="surface dr-list">
        {menu.modes.filter(m=>!errors||m.errors>0).map(m=>{
          const Icon=icons[m.key]
          return <button key={m.key} disabled={busy}
            onClick={()=>request(errors?'errors':'start',{mode:m.key,source,size})}>
            <span className="dr-symbol"><Icon size={21}/></span>
            <span>{m.name}<small>{errors?'Осталось заданий — '+m.errors:
              m.attempts?'Верно за всё время · '+m.correct+' из '+m.attempts:
              m.key==='translate'?'С примером и самооценкой':m.key==='choice'?'Варианты из колоды':m.key==='build'?'Из перемешанных частей':'Ввод с клавиатуры'}</small></span>
            <ChevronRight size={18}/>
          </button>
        })}
      </div>}
      {menu.errors>0&&<button className="dr-repeat" disabled={busy} onClick={()=>errors?request('errors',{size}):showErrors(true)}>
        <RotateCcw size={18}/>{errors?'Повторить вместе':'Повтор ошибок'} · {menu.errors}
      </button>}
      {errors?<button className="dr-repeat" onClick={goMenu}>Все режимы</button>:
        <button className="dr-repeat" disabled={busy} onClick={()=>request('quick',{size})}><Shuffle size={18}/>Быстрая тренировка</button>}
      {!errors&&<p>Быстрая тренировка смешивает режимы и берёт уже начатые слова. Если их пока нет, начнём с активного набора.</p>}
    </>}
    {q&&!q.done&&<>
      <section className="surface dr-task">
        <div className="line"><small>Задание {q.number} из {q.total}</small><small>Верно · {q.score}</small></div>
        <progress aria-label="Выполнено" max={q.total} value={q.number-1+Number(checked)}/>
        <p>{manual&&!q.translation?'Составь свою фразу по значению слова и сравни её с примером.':labels[q.mode][1]}</p>
        <h2>{q.prompt}</h2>
        {q.sentence&&<div className="dr-sentence" lang="en">{q.sentence}</div>}
        {q.options&&<div className="dr-options">
          {q.options.map((o,i)=><button key={i} lang="en"
            className={checked&&q.target===o?'dr-good':checked&&picked===i?'dr-bad':''}
            onClick={()=>{pick(i);void request('answer',{answer:i})}} disabled={checked||busy}>{o}</button>)}
        </div>}
        {q.parts&&!checked&&<>
          <div className="dr-bits dr-tray" lang="en">
            {!parts.length&&<small>Здесь появится предложение</small>}
            {parts.map(i=><button key={i} disabled={busy} onClick={()=>arrange(parts.filter(x=>x!==i))}>{q.parts![i]}</button>)}
          </div>
          <div className="dr-bits" lang="en">
            {q.parts.map((s,i)=>parts.includes(i)?null:<button key={i} disabled={busy}
              onClick={()=>arrange([...parts,i])}>{s}</button>)}
          </div>
        </>}
        {writing&&!checked&&<form onSubmit={e=>{e.preventDefault();if(draft.trim())void answer()}}>
          <input lang="en" value={draft} onChange={e=>write(e.target.value)} aria-label="Твой ответ" placeholder="Ответ по-английски"
            autoComplete="off" spellCheck={false} autoCorrect="off" autoCapitalize="none" maxLength={180} disabled={busy}/>
        </form>}
        {manual&&hidden&&<>
          <textarea lang="en" value={draft} onChange={e=>write(e.target.value)} rows={3} spellCheck={false}
            autoCorrect="off" aria-label="Твой перевод" placeholder="Напиши перевод или ответь мысленно"/>
          <small>Черновик остаётся на устройстве до выхода из задания. Смысл и грамматику проверяешь сам.</small>
        </>}
        {!hidden&&<div className="dr-result" role="status">
          {checked&&<b className={q.correct?'dr-good':'dr-bad'}>{q.correct?'Верно':'Добавлено к ошибкам'}</b>}
          {(draft||assembled)&&<p>Твой ответ</p>}
          {(draft||assembled)&&<div lang="en">{draft||assembled}</div>}
          <p>{manual?'Один из вариантов':'Ответ на карточке'}</p>
          <strong lang="en">{q.target}</strong>
          {q.example!==q.target&&<div lang="en">{q.example}</div>}
          {(manual||q.mode==='gap')&&<p>{q.word} — {q.meaning}</p>}
          {manual&&!checked&&<p>Сохранился ли смысл? Другой естественный вариант тоже подходит.</p>}
        </div>}
      </section>
      <div className="actions">
        {checked?<button disabled={busy} className="primary" onClick={()=>request('next')}>
          {q.number===q.total?'Итоги':'Дальше'}<ArrowRight size={18}/></button>:
        manual?q.revealed?<div className="dr-rate">
          <button disabled={busy} onClick={()=>request('rate',{correct:false})}>Повторить</button>
          <button className="primary" disabled={busy} onClick={()=>request('rate',{correct:true})}>Получилось</button>
        </div>:<button className="primary" disabled={busy} onClick={()=>request('reveal')}>Сверить с примером</button>:
        <>
          {!q.options&&<button className="primary" disabled={busy||(writing?!draft.trim():parts.length!==q.parts?.length)}
            onClick={answer}>Проверить</button>}
          <button disabled={busy} className="dr-repeat" onClick={()=>request('skip')}>Не помню</button>
        </>}
      </div>
    </>}
    {q?.done&&<section className="surface dr-finish">
      <CircleCheck size={42}/><h2>Верно {q.score} из {q.total}</h2>
      <p>Результат сохранён. Расписание повторений осталось прежним.</p>
      {q.errors>0&&<button className="dr-repeat" onClick={()=>request('errors',{size})} disabled={busy}>
        <RotateCcw size={18}/>Повтор ошибок · {q.errors}
      </button>}
      <button className="primary" onClick={goMenu} disabled={busy}>К режимам</button>
      <button onClick={close}>На главную</button>
    </section>}
  </div>
}
