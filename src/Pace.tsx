import {useState} from 'react'
import {Check, ChevronDown, ChevronRight, CircleHelp, Gauge, Layers, Lightbulb, MessageCircle, Minus, Pencil, Plus, Signal, Volume2} from 'lucide-react'
import type {Snapshot} from './main'
import {AutoplayChoice} from './Speak'
import './pace.css'

const presets = {
  calm: {name:'Спокойный', number:3},
  standard: {name:'Стандартный', number:5},
  intensive: {name:'Интенсивный', number:10}
}
type Mode = keyof typeof presets | 'custom'
export type PaceInfo = {
  mode:Mode, suggested:number, reason:string, accuracy:number|null, reviews:number,
  overdue:number, due:number, auto:boolean, personal:boolean, retention:number,
  status:string, progress:number, threshold:number, last:string|null
}
type Props = {
  initData:string, state:Snapshot, busy:boolean, edit:()=>void, choose:()=>void, level:()=>void, guide:()=>void, feedback?:()=>void,
  save:(values:{mode:Mode, number:number, auto:boolean})=>void
}

function Advice({pace, number, apply, busy}:{
  pace:PaceInfo, number:number, apply:()=>void, busy:boolean
}){
  return <div className="pace-advice">
    <h3><Lightbulb size={18}/>Рекомендация</h3>
    <p>{pace.reason}</p>
    {pace.suggested!==number&&<button type="button" onClick={apply} disabled={busy}>
      Подставить {pace.suggested} в день
    </button>}
    <details>
      <summary>Твои повторения<ChevronDown size={17}/></summary>
      <dl>
        <div><dt>За 14 дней</dt><dd>{pace.reviews}</dd></div>
        <div><dt>Удалось вспомнить</dt><dd>{pace.accuracy===null?'Пока нет данных':pace.accuracy+'%'}</dd></div>
        <div><dt>К повторению</dt><dd>{pace.due}</dd></div>
        <div><dt>Из них просрочено</dt><dd>{pace.overdue}</dd></div>
      </dl>
      <p>Для оценки берём повторения из всей колоды. Первые показы и шаги разучивания не учитываем.</p>
    </details>
  </div>
}

export function Pace({initData, state, busy, edit, save, choose, level, guide, feedback}:Props){
  const {pace, daily}=state
  const [mode,setMode]=useState(pace.mode)
  const [custom,setCustom]=useState(String(daily))
  const [auto,setAuto]=useState(pace.auto)
  const number=mode==='custom'?Number(custom):presets[mode].number
  const valid=mode!=='custom'||(/^\d+$/.test(custom)&&number<=100)
  const changed=mode!==pace.mode||!valid||number!==daily||auto!==pace.auto
  function pick(next:Mode,value?:number){
    edit()
    if(value!==undefined)setCustom(String(value))
    setMode(next)
  }
  return <div className="pace">
    <form onSubmit={event=>{
      event.preventDefault()
      if(changed&&valid&&!busy)save({mode,number,auto})
    }}>
      <section className="surface pace-limits" aria-labelledby="pace-title">
        <h2 id="pace-title"><Gauge size={22}/>Темп обучения</h2>
        <p>Выбери, сколько новых карточек брать в день. Знакомые вернутся по расписанию.</p>
        <div role="group" aria-label="Новых карточек в день" className="pace-options">
          {(['calm','standard','intensive','custom'] as const).map(key=>{
            const active=mode===key
            return <button type="button" key={key} disabled={busy}
              aria-pressed={active} onClick={()=>pick(key)}>
              <span>{key==='custom'?'Свой':presets[key].name}</span>
              <b>{key!=='custom'?presets[key].number:valid&&active?number:<Pencil size={18}/>}</b>
              {active&&<Check size={17} strokeWidth={3}/>}
            </button>
          })}
        </div>
        {mode==='custom'&&<div className="pace-custom">
          <label htmlFor="pace-number">Новых карточек в день</label>
          <div className="pace-stepper">
            <button type="button" aria-label="Уменьшить лимит" disabled={busy||!valid||number===0}
              onClick={()=>pick('custom',number-1)}><Minus size={20}/></button>
            <input type="number" id="pace-number" name="number" inputMode="numeric" min="0" max="100"
              step="1" required disabled={busy} value={custom} aria-invalid={!valid} aria-describedby="pace-rule"
              onChange={e=>{edit();setCustom(e.target.value)}}/>
            <button type="button" aria-label="Увеличить лимит" disabled={busy||!valid||number===100}
              onClick={()=>pick('custom',number+1)}><Plus size={20}/></button>
          </div>
          <p id="pace-rule" aria-live="polite">{!valid?'Введи целое число от 0 до 100.':
            number===0?'При таком лимите останутся только повторения.':'От 0 до 100. Поставь 0, чтобы только повторять.'}</p>
        </div>}
        <Advice pace={pace} busy={busy} number={valid?number:NaN}
          apply={()=>pick('custom',pace.suggested)}/>
      </section>
      <section className="surface pace-fsrs">
        <button type="button" className="pace-toggle" role="switch" aria-checked={auto}
          disabled={busy} onClick={()=>{edit();setAuto(!auto)}} aria-describedby="pace-description">
          Автооптимизация FSRS
          <span aria-hidden="true">{auto&&<Check size={15} strokeWidth={3}/>}</span>
        </button>
        <p id="pace-description">Цель FSRS — чтобы к моменту повтора ты помнил {pace.retention}% карточек.
          Автооптимизация подбирает параметры по твоим ответам. Дневной лимит остаётся за тобой.</p>
        <div className="pace-state" aria-live="polite">
          <strong>{pace.personal?'Личные параметры':'Стандартные параметры'}</strong>
          <p>{auto===pace.auto?pace.status:auto?'После сохранения включится автоматический подбор.':
            'После сохранения подбор остановится. Текущие параметры останутся.'}</p>
          {auto&&pace.threshold>0&&<>
            <div className="line"><span>Для подбора</span><b>{pace.progress} из {pace.threshold}</b></div>
            <progress aria-label="Повторений для подбора параметров" value={Math.min(pace.progress,pace.threshold)} max={pace.threshold}/>
          </>}
          {pace.last&&<small>Последняя проверка · {new Date(pace.last.slice(0,10)+'T12:00').toLocaleDateString('ru',
            {day:'numeric',month:'long',year:'numeric'})}</small>}
        </div>
      </section>
      {changed&&<div className="actions pace-save">
        {valid&&number!==daily&&<p aria-live="polite">Новых в день · сейчас {daily}, после сохранения {number}</p>}
        <button className="primary" type="submit" disabled={busy||!valid}>
          <Check size={19}/>{busy?'Сохраняем…':'Сохранить'}
        </button>
      </div>}
    </form>
    {state.sound&&<section className="surface">
      <h2><Volume2 size={22}/>Звук</h2>
      <p>Когда открываешь слово, звук можно включать сразу или по нажатию.</p>
      <AutoplayChoice initData={initData}/>
    </section>}
    <section className="surface pace-other">
      <button type="button" disabled={busy} onClick={choose}><Layers size={19}/>
        <span>Что учить<small>{state.needs_choice?'Выбери набор или основную колоду':state.deck}</small></span>
        <ChevronRight size={18}/>
      </button>
      <button type="button" disabled={busy} onClick={level}><Signal size={19}/>
        <span>Начальный уровень<small>{!state.start||state.start==='A1'?'Слова идут с самого начала':'Слова ниже '+state.start+' пропущены'}</small></span>
        <ChevronRight size={18}/>
      </button>
      <button type="button" disabled={busy} onClick={guide}><CircleHelp size={19}/>Что есть в приложении<ChevronRight size={18}/></button>
      <details>
        <summary>Как оценивать ответы<ChevronDown size={18}/></summary>
        <p>Вспомни значение слова во фразе. Если не вспомнил, выбери «Снова». Правильный ответ с усилием — «Трудно».
          Уверенный ответ — «Хорошо». Ответил сразу и без усилий — «Легко».</p>
      </details>
      {feedback&&<>
        <details>
          <summary>Команды бота<ChevronDown size={18}/></summary>
          <p>Чтобы включить напоминания, отправь в чат с ботом <code>/remind 09:30</code>. Чтобы получить свою колоду, отправь <code>/export</code>.</p>
        </details>
        <button type="button" disabled={busy} onClick={feedback}><MessageCircle size={19}/>Написать автору<ChevronRight size={18}/></button>
      </>}
    </section>
  </div>
}
