import {ArrowRight, BookOpen} from 'lucide-react'
import './lesson-banner.css'

export function Passport(){
  return <svg className="passport" viewBox="0 0 140 128" aria-hidden="true">
    <path d="M10 26Q43 -2 100 23T135 93Q108 130 43 111T10 26" fill="#d4edff" opacity=".13"/>
    <g transform="rotate(22 93 65)">
      <rect x="65" y="12" width="56" height="98" rx="7" fill="#f5fbff"/>
      <path d="M65 19a7 7 0 0 1 7-7h42a7 7 0 0 1 7 7v10H65" fill="#8aedd1"/>
      <path d="M91 39l-2-5h3l4 5 9-1-5-11h4l8 12 4 1q4 2 0 4l-4 1-8 12h-4l5-12-9-1-4 5h-3l2-6Z" fill="#2862bf"/>
      <path d="M73 69h40" stroke="#7197ac" strokeDasharray="3 3"/>
      <path d="M77 80v16m4-16v16m7-16v16m6-16v16m3-16v16m8-16v16m4-16v16" stroke="#385987" strokeWidth="2"/>
    </g>
    <g transform="rotate(-13 54 72)">
      <rect x="16" y="25" width="77" height="95" rx="8" fill="#092e6b" opacity=".4"/>
      <rect x="14" y="20" width="77" height="96" rx="7" fill="#091f53"/>
      <rect x="15" y="21" width="73" height="92" rx="6" fill="#d4e7ff"/>
      <rect x="13" y="18" width="76" height="94" rx="6" fill="#163473"/>
      <path d="M20 21v88" stroke="#24498d" strokeWidth="2"/>
      <g stroke="#ffd688" strokeWidth="1.8" fill="none">
        <circle cx="54" cy="64" r="18"/><ellipse cx="54" cy="64" rx="9" ry="18"/>
        <path d="M36 64h36M39 55q15 6 30 0M39 73q15-6 30 0M32 35h44" />
        <rect x="47" y="93" width="14" height="8" rx="1.5"/><circle cx="54" cy="97" r="1.5"/>
      </g>
    </g>
    <path d="m117 90 2 8 8 2-8 2-2 8-2-8-8-2 8-2ZM20 2l1.5 5.5L27 9l-5.5 1.5L20 16l-1.5-5.5L13 9l5.5-1.5Z" fill="#fff"/>
  </svg>
}

export function LessonBanner({onClick,disabled,label='Открыть урок'}:{
  onClick:()=>void,disabled:boolean,label?:string
}){
  return <button className="lesson-banner" onClick={onClick} disabled={disabled}>
    <span>
      <small><BookOpen size={15}/>Подробный урок · B2</small>
      <b lang="en">Remember doing<br/>или remember to do?</b>
      <span>{label}<ArrowRight size={17}/></span>
    </span>
    <Passport/>
  </button>
}
