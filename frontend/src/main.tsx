import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowLeft, ArrowRight, BookOpen, Camera, Check, ChevronRight,
  Clock3, CookingPot, Download, FileAudio, FileVideo, Flame, LayoutDashboard,
  LoaderCircle, Menu, MessageCircle, Mic, MicOff, Pause, Play, Plus,
  RotateCcw, ScanLine, Search, Send, Sparkles, Upload, UsersRound,
  UtensilsCrossed, Volume2, X,
} from 'lucide-react'
import './styles.css'

type Ingredient = { name: string; amount: number | null; unit: string; estimated?: boolean }
type Step = { text: string; reference?: string | null; timestamp?: number | null; voice_quote?: string | null; sensory_cue?: string | null; timer_seconds?: number | null; timer_cue?: string | null }
type Recipe = {
  id: string; title: string; region: string; minutes: number; servings: number
  description: string; image: string; source: string; ingredients: Ingredient[]; steps: Step[]
  main_ingredient?: string; taste_preferences?: string
  clarifications?: string[]; questions?: string[]; video?: string; audio?: string; transcript?: string
}
type Status = { storage: string; agents_enabled: boolean; agent_provider?: string; ingredient_model_ready: boolean; supported_ingredients: string[]; transcription_enabled: boolean; transcription_provider?: string }
type Page = 'overview' | 'library' | 'cook' | 'scanner' | 'recipe'
type Session = { recipeId: string; servings: number; step: number }
type Prediction = { label: string; confidence: number; form?: string; visual_cue?: string }
type Job = { id: string; status: string; progress?: string; error?: string; recipe_id?: string }
type WebSpeechResult = { isFinal: boolean; 0: { transcript: string } }
type WebSpeechRecognitionEvent = { resultIndex: number; results: ArrayLike<WebSpeechResult> }
type BrowserSpeechRecognition = {
  lang: string; continuous: boolean; interimResults: boolean
  onresult: ((event: WebSpeechRecognitionEvent) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
  start: () => void; stop: () => void
}
type SpeechRecognitionConstructor = new () => BrowserSpeechRecognition

async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch('/api' + path, options)
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(typeof data?.detail === 'string' ? data.detail : `Kitchen service returned HTTP ${response.status}. Restart the backend if it was recently updated.`)
  }
  return response.json() as Promise<T>
}
function readSession(): Session | null {
  try { return JSON.parse(localStorage.getItem('andaaz-session') || 'null') } catch { return null }
}
function quantity(amount: number | null, unit: string, ratio = 1) {
  if (amount === null) return unit.toLowerCase() === 'to taste' ? 'to taste' : 'quantity needed'
  const n = Math.round(amount * ratio)
  return String(n) + (unit === 'whole' ? '' : ' ' + unit)
}
function isPowder(prediction: Prediction) {
  return prediction.form === 'powder' || prediction.form === 'ground' || /powder/i.test(prediction.label)
}
function formatTimer(seconds: number) {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}
function BrandMark({ small = false }: { small?: boolean }) {
  return <span className={'brand-mark' + (small ? ' small' : '')} aria-hidden="true">
    <svg viewBox="0 0 48 48" fill="none">
      <path d="M9 25h30c-1.4 8.1-7 12.5-15 12.5S10.5 33.1 9 25Z" stroke="currentColor" strokeWidth="2.3" strokeLinejoin="round" />
      <path d="M15 40h18M16 20c-3-3 3-5 1-9M24 20c-3-3 3-6 1-11M32 20c-3-3 3-5 1-9" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" />
    </svg>
  </span>
}
function Meta({ recipe }: { recipe: Recipe }) {
  return <div className="meta"><span><Clock3 size={16} /> {recipe.minutes} min</span><i /><span><UsersRound size={16} /> {recipe.servings} servings</span></div>
}
function RecipeCard({ recipe, open }: { recipe: Recipe; open: () => void }) {
  return <button className="recipe-card" onClick={open}>
    <div className="card-image"><img src={recipe.image || '/images/curry.jpg'} alt="" /></div>
    <div className="card-body">
      <div className="card-region">{recipe.region}</div>
      <div className="card-title">{recipe.title}<ArrowRight size={18} /></div>
      <Meta recipe={recipe} />
    </div>
  </button>
}
function App() {
  const [page, setPage] = useState<Page>('overview')
  const [recipes, setRecipes] = useState<Recipe[]>([])
  const [status, setStatus] = useState<Status | null>(null)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState('')
  const [session, setSession] = useState<Session | null>(readSession)
  const [importOpen, setImportOpen] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [search, setSearch] = useState('')
  const [loading, setLoading] = useState(true)
  async function refresh() {
    setLoading(true); setError('')
    try {
      const [r, s] = await Promise.all([api<Recipe[]>('/recipes'), api<Status>('/status')])
      setRecipes(r); setStatus(s)
    } catch (e) { setError(e instanceof Error ? e.message : 'Unable to connect to the kitchen service.') }
    finally { setLoading(false) }
  }
  useEffect(() => { void refresh() }, [])
  useEffect(() => { localStorage.setItem('andaaz-session', JSON.stringify(session)) }, [session])
  function navigate(next: Page) { setPage(next); setMenuOpen(false); window.scrollTo({ top: 0 }) }
  function openRecipe(id: string) { setSelected(id); navigate('recipe') }
  function start(recipe: Recipe, servings = recipe.servings) {
    setSession({ recipeId: recipe.id, servings, step: 0 }); navigate('cook')
  }
  const featured = recipes[0]
  const activeRecipe = recipes.find(r => r.id === selected)
  const cookingRecipe = recipes.find(r => r.id === session?.recipeId)
  const labels: Record<Page, string> = { overview: 'Overview', library: 'Recipe library', cook: 'Cook along', scanner: 'Ingredient scanner', recipe: 'Recipe library' }
  const nav = [
    { page: 'overview' as const, icon: LayoutDashboard, label: 'Overview' },
    { page: 'library' as const, icon: BookOpen, label: 'Recipe library' },
    { page: 'cook' as const, icon: CookingPot, label: 'Cook along' },
    { page: 'scanner' as const, icon: ScanLine, label: 'Ingredient scanner' },
  ]
  return <div className="app-shell">
    <div className="mobile-bar"><div className="brand"><BrandMark small /><span>Andaaz Se</span></div><button className="icon-button" onClick={() => setMenuOpen(!menuOpen)} aria-label="Toggle navigation"><Menu size={22} /></button></div>
    {menuOpen && <div className="menu-scrim" onClick={() => setMenuOpen(false)} />}
    <aside className={'sidebar' + (menuOpen ? ' open' : '')}>
      <div className="brand"><BrandMark /><div><strong>Andaaz Se</strong><small>COOKING STUDIO</small></div></div>
      <div className="nav-group"><div className="nav-heading">Workspace</div>
        {nav.map(({ page: p, icon: Icon, label }) => <button key={p} className={'nav-item' + ((page === p || (page === 'recipe' && p === 'library')) ? ' active' : '')} onClick={() => navigate(p)}>
          <Icon size={20} strokeWidth={1.8} /><span>{label}</span>
        </button>)}
      </div>
      <div className="sidebar-footer"><div className="workspace-icon"><UtensilsCrossed size={19} /></div><div><strong>Kitchen workspace</strong><small>{status ? status.storage + ' storage' : 'Connecting…'}</small></div></div>
    </aside>
    <main className="main-area">
      <header className="topbar">
        <div className="breadcrumb"><span>Workspace</span><ChevronRight size={15} /><strong>{labels[page]}</strong></div>
        <div className="connection"><span className={'status-dot' + (status ? '' : ' offline')} />{status ? 'Workspace connected' : 'Connecting'}</div>
      </header>
      <div className="content">
        {error && <div className="notice error">Could not connect to the kitchen service. {error} <button onClick={() => void refresh()}>Retry</button></div>}
        {loading && !recipes.length && <div className="loading"><LoaderCircle className="spin" /> Loading your kitchen…</div>}
        {page === 'overview' && <>
          <section className="intro-hero">
            <div className="intro-copy"><div className="eyebrow">ANDAAZ SE · COOKING STUDIO</div><h1>Preserve the recipe.<br /><em>Pass on the instinct.</em></h1>
              <p>Turn family cooking videos and voice recordings into serving-sized recipes, clear cooking steps, and the little cues that make a dish feel like home.</p>
              <div className="hero-actions"><button className="button primary" onClick={() => setImportOpen(true)}><Plus size={17} /> Import a recipe</button><button className="hero-link intro-link" onClick={() => navigate('library')}>Explore your library <ArrowRight size={17} /></button></div>
            </div><div className="intro-art" aria-hidden="true"><div className="intro-art-ring"/><BrandMark/><span>from one<br />generation<br />to the next</span></div>
          </section>
          <div className="page-heading overview-heading"><div><div className="eyebrow">YOUR KITCHEN</div><h2>Kitchen overview</h2><p>Your recipes and cooking tools, all in one place.</p></div>
            <button className="button secondary" onClick={() => setImportOpen(true)}><Plus size={18} /> Import audio or video</button>
          </div>
          {featured && <section className="hero">
            <div className="hero-photo" style={{ backgroundImage: 'url("' + featured.image + '")' }} />
            <div className="hero-content">
              <div className="hero-kicker"><Sparkles size={15} /> FEATURED RECIPE</div>
              <h2>{featured.title}</h2>
              <p>{featured.description}</p>
              <Meta recipe={featured} />
              <div className="hero-actions"><button className="button hero-button" onClick={() => start(featured)}><Flame size={17} /> Start cooking</button>
                <button className="hero-link" onClick={() => openRecipe(featured.id)}>View recipe <ArrowRight size={17} /></button></div>
            </div>
          </section>}
          {recipes.length > 0 && <section className="section">
            <div className="section-heading"><div><div className="eyebrow">YOUR COLLECTION</div><h2>Recipe library</h2></div>
              <button className="text-link" onClick={() => navigate('library')}>View all <ArrowRight size={17} /></button></div>
            <div className="card-grid">{recipes.slice(1, 4).map(r => <RecipeCard key={r.id} recipe={r} open={() => openRecipe(r.id)} />)}</div>
          </section>}
        </>}
        {page === 'library' && <>
          <div className="page-heading"><div><div className="eyebrow">YOUR COLLECTION</div><h1>Recipe library</h1><p>Browse your saved recipes and imported cooking videos.</p></div>
            <button className="button primary" onClick={() => setImportOpen(true)}><Plus size={18} /> Import audio or video</button></div>
          <label className="search-field"><Search size={19} /><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search recipes or regions" /></label>
          <div className="card-grid library-grid">{recipes.filter(r => (r.title + ' ' + r.region).toLowerCase().includes(search.toLowerCase())).map(r => <RecipeCard key={r.id} recipe={r} open={() => openRecipe(r.id)} />)}</div>
          {!loading && recipes.length > 0 && !recipes.some(r => (r.title + ' ' + r.region).toLowerCase().includes(search.toLowerCase())) && <div className="empty">No recipes match your search.</div>}
        </>}
        {page === 'recipe' && activeRecipe && <RecipeDetail recipe={activeRecipe} back={() => navigate('library')} start={n => start(activeRecipe, n)} refresh={refresh} />}
        {page === 'cook' && (session && cookingRecipe ? <CookAlong recipe={cookingRecipe} session={session} update={setSession} finish={() => { setSession(null); navigate('library') }} /> :
          <><div className="page-heading"><div><div className="eyebrow">GUIDED COOKING</div><h1>Cook along</h1><p>Your active cooking session appears here, one step at a time.</p></div></div>
            <section className="panel cook-empty"><div className="cook-empty-icon"><CookingPot size={28} /></div><div><h2>No active cooking session</h2><p className="muted">Choose a saved recipe in your library and press Start cooking. Your guided steps, timers and voice controls will open here.</p>
              <div className="scan-actions">{recipes.length > 0 ? <button className="button primary" onClick={() => navigate('library')}><BookOpen size={17} /> Choose from recipe library</button> : <button className="button primary" onClick={() => setImportOpen(true)}><Plus size={17} /> Import audio or video</button>}</div>
            </div></section></>)}
        {page === 'scanner' && <IngredientScanner status={status} />}
      </div>
    </main>
    {importOpen && <ImportModal close={() => setImportOpen(false)} completed={async id => { await refresh(); setImportOpen(false); openRecipe(id) }} />}
  </div>
}

function RecipeDetail({ recipe, back, start, refresh }: { recipe: Recipe; back: () => void; start: (n: number) => void; refresh: () => Promise<void> }) {
  const [servings, setServings] = useState(recipe.servings)
  const [note, setNote] = useState('')
  const [message, setMessage] = useState('')
  const [scaleMessage, setScaleMessage] = useState('')
  const [scaling, setScaling] = useState(false)
  const [editing, setEditing] = useState(false)
  async function saveNote(e: React.FormEvent) {
    e.preventDefault()
    try {
      await api('/recipes/' + recipe.id + '/clarifications', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: note }) })
      setNote(''); setMessage('Clarification saved.'); await refresh()
    } catch (e) { setMessage((e as Error).message) }
  }
  async function recalculateQuantities() {
    setScaling(true); setScaleMessage('')
    try {
      await api('/recipes/' + recipe.id + '/scale', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ servings }) })
      await refresh(); setScaleMessage(`Gemini updated quantities for ${servings} servings.`)
    } catch (e) { setScaleMessage((e as Error).message) } finally { setScaling(false) }
  }
  return <>
    <button className="back-link" onClick={back}><ArrowLeft size={17} /> Recipe library</button>
    <div className="detail-hero"><img src={recipe.image || '/images/curry.jpg'} alt="" /><div><div className="eyebrow">{recipe.region} · {recipe.source}</div><h1>{recipe.title}</h1><p>{recipe.description}</p><Meta recipe={recipe} />
      <div className="scan-actions recipe-actions"><button className="button primary" onClick={() => start(servings)}><Flame size={17} /> Start cooking</button>
        <button className="button secondary" onClick={() => window.print()}><Download size={16} /> Save as PDF</button>
        <button className="button secondary" onClick={() => setEditing(true)}>Edit recipe</button></div></div></div>
    {recipe.video && <section className="panel source-video"><div className="panel-heading"><div><div className="eyebrow">SOURCE VIDEO</div><h2>Original cooking video</h2></div></div>
      <video controls preload="metadata" src={recipe.video}>Your browser cannot play this video.</video>
    </section>}
    {recipe.audio && <section className="panel source-audio"><div className="panel-heading"><div><div className="eyebrow">SOURCE AUDIO</div><h2>Original cooking audio</h2></div></div>
      <audio controls preload="metadata" src={recipe.audio}>Your browser cannot play this audio.</audio>
    </section>}
    {recipe.transcript && <section className="panel source-transcript"><details><summary>{recipe.video ? 'Video transcript' : 'Audio transcript'}</summary><pre className="transcript-text">{recipe.transcript}</pre></details></section>}
    {recipe.taste_preferences && <section className="panel"><h2>Your taste changes</h2><p>{recipe.taste_preferences}</p></section>}
    <div className="detail-columns"><section className="panel"><div className="panel-heading"><h2>Ingredients</h2>
      <div className="stepper"><button onClick={() => setServings(Math.max(1, servings - 1))} aria-label="Fewer servings">−</button><span>{servings}</span><button onClick={() => setServings(Math.min(40, servings + 1))} aria-label="More servings">+</button></div></div>
      <p className="muted">Quantities scaled for {servings} servings. Adjust to taste as needed.</p>
      {recipe.ingredients.map((i, n) => <div className="ingredient" key={n}><span>{i.name}{recipe.main_ingredient?.toLowerCase() === i.name.toLowerCase() && <small className="muted"> · Main ingredient</small>}</span><strong>{i.estimated && i.amount !== null ? '~' : ''}{quantity(i.amount, i.unit, servings / recipe.servings)}</strong></div>)}
      {recipe.source === 'Video import' && <div className="step-actions"><button className="button secondary" disabled={scaling} onClick={() => void recalculateQuantities()}><Sparkles size={16} /> {scaling ? 'Calculating…' : `Calculate for ${servings} servings`}</button></div>}
      {scaleMessage && <p className="note">{scaleMessage}</p>}
    </section><section className="panel"><h2>Cooking steps</h2><p className="muted">Review the extracted sequence and reference screenshots from the source when available.</p>
      {recipe.steps.map((s, n) => <div className="instruction recipe-step" key={n}><span>{n + 1}</span><div><p>{s.text}</p>
        {s.voice_quote && <small className="recipe-cue"><strong>Cook’s words:</strong> {s.voice_quote}</small>}
        {s.sensory_cue && <small className="recipe-cue"><strong>Look for:</strong> {s.sensory_cue}</small>}
        {s.reference && <img className="step-reference" src={s.reference} alt={'Reference frame for step ' + (n + 1)} />}
      </div></div>)}
    </section></div>
    <section className="panel notes-panel"><h2>Creator clarifications</h2><p className="muted">Record details about quantities or instructions for future cooks.</p>
      {recipe.questions?.map((q, n) => <p className="note" key={'q' + n}>Question for the creator · {q}</p>)}
      {recipe.clarifications?.map((c, n) => <p className="note" key={n}>{c}</p>)}
      <form className="inline-form" onSubmit={saveNote}><input required value={note} onChange={e => setNote(e.target.value)} placeholder="Add a clarification" /><button className="button primary">Save</button></form>
      {message && <p className="muted">{message}</p>}
    </section>
    {editing && <RecipeEditor recipe={recipe} close={() => setEditing(false)} saved={async () => { await refresh(); setEditing(false) }} />}
  </>
}

function RecipeEditor({ recipe, close, saved }: { recipe: Recipe; close: () => void; saved: () => Promise<void> }) {
  const [draft, setDraft] = useState<Recipe>(JSON.parse(JSON.stringify(recipe)))
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  function changeIngredient(index: number, change: Partial<Ingredient>) {
    setDraft({ ...draft, ingredients: draft.ingredients.map((item, i) => i === index ? { ...item, ...change } : item) })
  }
  async function save(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setMessage('')
    try {
      await api('/recipes/' + recipe.id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(draft) })
      await saved()
    } catch (e) { setMessage((e as Error).message) } finally { setBusy(false) }
  }
  return <div className="modal-backdrop"><div className="modal editor" role="dialog" aria-modal="true" aria-label="Edit recipe">
    <div className="panel-heading"><h2>Edit recipe</h2><button className="icon-button" onClick={close} aria-label="Close editor"><X size={20} /></button></div>
    <form className="modal-form" onSubmit={save}>
      <label>Recipe name<input required value={draft.title} onChange={e => setDraft({ ...draft, title: e.target.value })} /></label>
      <div className="edit-row"><label>Servings<input type="number" min="1" max="40" required value={draft.servings} onChange={e => setDraft({ ...draft, servings: Number(e.target.value) })} /></label>
        <label>Minutes<input type="number" min="1" max="1440" required value={draft.minutes} onChange={e => setDraft({ ...draft, minutes: Number(e.target.value) })} /></label></div>
      <strong>Ingredients</strong>
      {draft.ingredients.map((item, i) => <div className="edit-row ingredient-edit" key={i}>
        <input aria-label="Ingredient name" required value={item.name} onChange={e => changeIngredient(i, { name: e.target.value })} />
        <input aria-label="Amount" type="number" min="0" step="any" value={item.amount ?? ''} onChange={e => changeIngredient(i, { amount: e.target.value === '' ? null : Number(e.target.value) })} />
        <input aria-label="Unit" required value={item.unit} onChange={e => changeIngredient(i, { unit: e.target.value })} />
      </div>)}
      <button type="button" className="button secondary" onClick={() => setDraft({ ...draft, ingredients: [...draft.ingredients, { name: '', amount: null, unit: 'to taste' }] })}><Plus size={16} /> Add ingredient</button>
      <strong>Steps</strong>
      {draft.steps.map((item, i) => <label key={i}>Step {i + 1}<textarea required value={item.text} onChange={e => setDraft({ ...draft, steps: draft.steps.map((s, n) => n === i ? { ...s, text: e.target.value } : s) })} /></label>)}
      <button type="button" className="button secondary" onClick={() => setDraft({ ...draft, steps: [...draft.steps, { text: '' }] })}><Plus size={16} /> Add step</button>
      {draft.questions && draft.questions.length > 0 && <><strong>Creator questions</strong>{draft.questions.map((q, i) =>
        <label className="resolve-question" key={i}><input type="checkbox" onChange={e => {
          if (e.target.checked) setDraft({ ...draft, questions: draft.questions?.filter((_, n) => n !== i) })
        }} /> Mark resolved · {q}</label>)}</>}
      {message && <p className="notice error">{message}</p>}
      <button className="button primary" disabled={busy}>Save changes</button>
    </form>
  </div></div>
}

function CookAlong({ recipe, session, update, finish }: { recipe: Recipe; session: Session; update: (s: Session | null) => void; finish: () => void }) {
  const [cookRecipe, setCookRecipe] = useState(recipe)
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState('')
  const [flame, setFlame] = useState('unsure')
  const [photoFile, setPhotoFile] = useState<File | null>(null)
  const [audioFile, setAudioFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [voiceListening, setVoiceListening] = useState(false)
  const [voiceMessage, setVoiceMessage] = useState('')
  const readLanguage = 'en-IN'
  const [speechPlaying, setSpeechPlaying] = useState(false)
  const [speechPaused, setSpeechPaused] = useState(false)
  const [timerLoading, setTimerLoading] = useState(false)
  const [timerError, setTimerError] = useState('')
  const [timerRemaining, setTimerRemaining] = useState<number | null>(null)
  const [timerRunning, setTimerRunning] = useState(false)
  const [timerDone, setTimerDone] = useState(false)
  const recognitionRef = useRef<BrowserSpeechRecognition | null>(null)
  const listeningRef = useRef(false)
  const step = Math.min(session.step, cookRecipe.steps.length - 1)
  const current = cookRecipe.steps[step]
  async function loadStepTimers() {
    setTimerLoading(true); setTimerError('')
    try {
      const result = await api<{ steps: Step[] }>('/recipes/' + recipe.id + '/timings', { method: 'POST' })
      setCookRecipe(previous => ({ ...previous, steps: result.steps }))
    } catch (e) { setTimerError((e as Error).message) }
    finally { setTimerLoading(false) }
  }
  useEffect(() => {
    setCookRecipe(recipe)
    if (recipe.steps.every(item => Object.prototype.hasOwnProperty.call(item, 'timer_seconds'))) return
    void loadStepTimers()
  }, [recipe.id])
  useEffect(() => {
    setTimerRemaining(current?.timer_seconds ?? null)
    setTimerRunning(false)
    setTimerDone(false)
  }, [recipe.id, step, current?.timer_seconds])
  useEffect(() => {
    if (!timerRunning) return
    const interval = window.setInterval(() => setTimerRemaining(value => value === null ? null : Math.max(0, value - 1)), 1000)
    return () => window.clearInterval(interval)
  }, [timerRunning])
  useEffect(() => {
    if (!timerRunning || timerRemaining !== 0) return
    setTimerRunning(false)
    setTimerDone(true)
    if ('speechSynthesis' in window) {
      const reminder = new SpeechSynthesisUtterance('Timer finished. Check the cooking cues for this step.')
      reminder.lang = readLanguage
      window.speechSynthesis.speak(reminder)
    }
  }, [timerRunning, timerRemaining, readLanguage])
  function readStep(index = step) {
    if (!('speechSynthesis' in window)) { setVoiceMessage('Read aloud is not supported by this browser.'); return }
    const text = cookRecipe.steps[index]?.text
    if (!text) return
    window.speechSynthesis.cancel()
    const utterance = new SpeechSynthesisUtterance(`Step ${index + 1}. ${text}`)
    utterance.lang = readLanguage
    const voice = window.speechSynthesis.getVoices().find(item => item.lang.toLowerCase() === readLanguage.toLowerCase())
      || window.speechSynthesis.getVoices().find(item => item.lang.toLowerCase().startsWith('en'))
    if (voice) utterance.voice = voice
    utterance.onstart = () => { setSpeechPlaying(true); setSpeechPaused(false) }
    utterance.onend = () => { setSpeechPlaying(false); setSpeechPaused(false) }
    utterance.onerror = () => { setSpeechPlaying(false); setSpeechPaused(false) }
    window.speechSynthesis.speak(utterance)
  }
  const stepActionsRef = useRef({ step, recipe: cookRecipe, finish, moveTo: (_next: number) => {}, readStep: (_index: number) => {} })
  stepActionsRef.current = { step, recipe: cookRecipe, finish, moveTo: (next) => moveTo(next), readStep }
  useEffect(() => () => {
    listeningRef.current = false
    recognitionRef.current?.stop()
    if ('speechSynthesis' in window) window.speechSynthesis.cancel()
  }, [])
  function toggleVoiceCommands() {
    if (listeningRef.current) {
      listeningRef.current = false
      recognitionRef.current?.stop()
      setVoiceListening(false)
      setVoiceMessage('Voice commands are off.')
      return
    }
    const speechWindow = window as Window & { SpeechRecognition?: SpeechRecognitionConstructor; webkitSpeechRecognition?: SpeechRecognitionConstructor }
    const Recognition = speechWindow.SpeechRecognition || speechWindow.webkitSpeechRecognition
    if (!Recognition) {
      setVoiceMessage('Voice commands are not supported by this browser. Try Chrome or Edge.')
      return
    }
    try {
      const recognition = recognitionRef.current || new Recognition()
      recognitionRef.current = recognition
      recognition.lang = 'en-IN'
      recognition.continuous = true
      recognition.interimResults = false
      recognition.onresult = (event) => {
        const result = event.results[event.results.length - 1]
        if (!result?.isFinal) return
        const command = result[0].transcript.toLowerCase().trim().replace(/[.!?,]+$/g, '')
        const actions = stepActionsRef.current
        if (/^(next|next step|go next)( please)?$/.test(command)) {
          if (actions.step >= actions.recipe.steps.length - 1) actions.finish()
          else {
            const next = actions.step + 1
            actions.moveTo(next)
            actions.readStep(next)
          }
          setVoiceMessage('Moving to the next step.')
        } else if (/^(repeat|read again|say that again)( please)?$/.test(command)) {
          actions.readStep(actions.step)
          setVoiceMessage('Repeating this step.')
        } else if (/^(pause|stop reading)( please)?$/.test(command)) {
          if ('speechSynthesis' in window) window.speechSynthesis.pause()
          setSpeechPaused(true)
          setVoiceMessage('Reading paused. Say “resume” to continue.')
        } else if (/^(resume|continue reading)( please)?$/.test(command)) {
          if ('speechSynthesis' in window) window.speechSynthesis.resume()
          setSpeechPaused(false)
          setVoiceMessage('Continuing the step.')
        }
      }
      recognition.onerror = (event) => {
        if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
          listeningRef.current = false
          setVoiceListening(false)
          setVoiceMessage('Microphone access was blocked. Allow microphone access to use voice commands.')
        }
      }
      recognition.onend = () => {
        if (listeningRef.current) window.setTimeout(() => {
          if (listeningRef.current) { try { recognition.start() } catch { /* already restarting */ } }
        }, 250)
        else setVoiceListening(false)
      }
      listeningRef.current = true
      recognition.start()
      setVoiceListening(true)
      setVoiceMessage('Voice commands and read aloud are on. Say “next step”, “repeat”, or “pause”.')
      readStep()
    } catch {
      listeningRef.current = false
      setVoiceListening(false)
      setVoiceMessage('Could not start voice commands. Check microphone permission and try again.')
    }
  }
  function pauseOrResumeSpeech() {
    if (!('speechSynthesis' in window)) return
    if (speechPaused) { window.speechSynthesis.resume(); setSpeechPaused(false) }
    else { window.speechSynthesis.pause(); setSpeechPaused(true) }
  }
  function resetTimer() {
    setTimerRemaining(current?.timer_seconds ?? null)
    setTimerRunning(false)
    setTimerDone(false)
  }
  async function ask(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setAnswer('')
    try {
      const form = new FormData()
      form.append('recipe_id', recipe.id); form.append('step', String(step)); form.append('servings', String(session.servings)); form.append('flame', flame); form.append('question', question)
      if (photoFile) form.append('photo', photoFile)
      if (audioFile) form.append('audio', audioFile)
      const result = await api<{ answer: string; audio_transcript?: string }>('/check-step', { method: 'POST', body: form })
      setAnswer((result.audio_transcript ? `Heard: ${result.audio_transcript}\n\n` : '') + result.answer); setQuestion('')
    } catch (e) { setAnswer((e as Error).message) } finally { setBusy(false) }
  }
  function moveTo(next: number) {
    update({ ...session, step: next }); setQuestion(''); setAnswer(''); setFlame('unsure'); setPhotoFile(null); setAudioFile(null)
  }
  return <>
    <div className="page-heading"><div><div className="eyebrow">GUIDED COOKING</div><h1>{cookRecipe.title}</h1><p>Cooking for {session.servings} · Step {step + 1} of {cookRecipe.steps.length}</p></div></div>
    <div className="progress-track"><span style={{ width: ((step + 1) / cookRecipe.steps.length * 100) + '%' }} /></div>
    <div className="detail-columns"><section className="panel"><div className="eyebrow">CURRENT STEP</div><h2>Step {step + 1}</h2>
      {current.reference && <img className="reference-image" src={current.reference} alt="Original recipe reference frame" />}
      <p className="step-text">{current.text}</p>
      {current.voice_quote && <p className="recipe-cue"><strong>Cook’s words:</strong> {current.voice_quote}</p>}
      {current.sensory_cue && <p className="recipe-cue"><strong>Look for:</strong> {current.sensory_cue}</p>}
      {timerLoading && <p className="muted" role="status">Estimating a timer for this dish and step…</p>}
      {timerError && <div className="note">{timerError} <button className="text-link" onClick={() => void loadStepTimers()}>Try again</button></div>}
      {!timerLoading && !timerError && current.timer_seconds == null && <p className="muted">No wait timer for this step. Follow the visual and texture cues.</p>}
      {current.timer_seconds != null && timerRemaining != null && <div className="step-timer">
        <div><div className="eyebrow">DISH-SPECIFIC TIMER</div><strong className="timer-display">{formatTimer(timerRemaining)}</strong>
          <p className="muted">Suggested time for this step · check the food when it ends.</p>
          {current.timer_cue && <small>Check for: {current.timer_cue}</small>}
          {timerDone && <p className="note" role="status">Timer finished. Check the cue before continuing.</p>}
        </div>
        <div className="timer-actions">
          <button className="button primary" onClick={() => { setTimerDone(false); setTimerRunning(!timerRunning) }}><>{timerRunning ? <Pause size={16} /> : <Play size={16} />}{timerRunning ? ' Pause timer' : timerRemaining === current.timer_seconds ? ' Start timer' : ' Resume timer'}</></button>
          <button className="button secondary" onClick={resetTimer}><RotateCcw size={16} /> Reset</button>
        </div>
      </div>}
      <div className="scan-actions voice-controls">
        <button className="button secondary" onClick={() => readStep()}><Volume2 size={16} /> Read aloud</button>
        {speechPlaying && <button className="button secondary" onClick={pauseOrResumeSpeech}>{speechPaused ? <Play size={16} /> : <Pause size={16} />}{speechPaused ? ' Resume' : ' Pause'}</button>}
        <button className="button secondary" onClick={toggleVoiceCommands}>{voiceListening ? <MicOff size={16} /> : <Mic size={16} />}{voiceListening ? ' Turn voice commands off' : ' Turn voice commands on'}</button>
      </div>
      {voiceMessage && <p className="muted" role="status">{voiceMessage}</p>}
      <details className="scaled-list"><summary>Ingredients for {session.servings} servings</summary>
        {cookRecipe.ingredients.map((i, n) => <div className="ingredient" key={n}><span>{i.name}</span><strong>{i.estimated && i.amount !== null ? '~' : ''}{quantity(i.amount, i.unit, session.servings / cookRecipe.servings)}</strong></div>)}
      </details>
      <div className="step-actions"><button className="button secondary" disabled={step === 0} onClick={() => moveTo(step - 1)}><ArrowLeft size={16} /> Previous</button>
        <button className="button primary" onClick={() => { if (step === cookRecipe.steps.length - 1) finish(); else moveTo(step + 1) }}>{step === cookRecipe.steps.length - 1 ? 'Finish cooking' : 'Next step'} <ArrowRight size={16} /></button></div>
    </section><section className="panel"><h2><MessageCircle size={20} /> Check this step with Groq</h2><p className="muted">Choose a flame and tap Check. Add a note, photo or audio for context. Photo/audio check cooking progress only.</p>
      <form className="ask-form" onSubmit={ask}><fieldset className="choice-field"><legend>Current flame</legend><div className="choice-pills">{[['unsure', 'Not sure'], ['off', 'Off'], ['low', 'Low'], ['medium', 'Medium'], ['high', 'High']].map(([value, label]) => <button type="button" key={value} className={'choice-pill' + (flame === value ? ' selected' : '')} aria-pressed={flame === value} onClick={() => setFlame(value)}>{label}</button>)}</div></fieldset><textarea value={question} onChange={e => setQuestion(e.target.value)} placeholder="What ingredient did you add? What do you see, smell, or hear? Any sign it may be burning?" />
        <div className="scan-actions"><label className="button secondary upload-label"><Camera size={16} /> Add cooking photo<input type="file" accept="image/*" capture="environment" onChange={e => setPhotoFile(e.target.files?.[0] || null)} /></label>
          <label className="button secondary upload-label"><Upload size={16} /> Upload audio file<input type="file" accept="audio/*" onChange={e => setAudioFile(e.target.files?.[0] || null)} /></label></div>
        {photoFile && <small className="muted">Photo: {photoFile.name}</small>}{audioFile && <small className="muted">Audio: {audioFile.name}</small>}
        <button className="button primary" disabled={busy || (flame === 'unsure' && !question.trim() && !photoFile && !audioFile)}><Send size={16} /> {busy ? 'Sending…' : 'Check flame and step'}</button></form>
      {answer && <div className="note"><ul className="answer-points">{answer.split(/\n+/).map(line => line.trim()).filter(Boolean).map((line, index) => <li key={index}>{line}</li>)}</ul></div>}
    </section></div>
  </>
}

function IngredientScanner({ status }: { status: Status | null }) {
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState('')
  const [results, setResults] = useState<Prediction[] | null>(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!file) { setPreview(''); return }
    const url = URL.createObjectURL(file); setPreview(url); return () => URL.revokeObjectURL(url)
  }, [file])
  function choose(f?: File) { if (f) { setFile(f); setResults(null); setMessage('') } }
  async function identify() {
    if (!file) return
    setBusy(true); setMessage(''); setResults(null)
    const form = new FormData(); form.append('image', file)
    try { const r = await api<{ predictions: Prediction[] }>('/ingredients/identify', { method: 'POST', body: form }); setResults(r.predictions) }
    catch (e) { setMessage((e as Error).message) } finally { setBusy(false) }
  }
  return <>
    <div className="page-heading"><div><div className="eyebrow">IMAGE RECOGNITION</div><h1>Ingredient scanner</h1><p>Capture one clear spice, fruit, vegetable or pantry ingredient, whole or powdered. Groq compares its visible color, form and texture.</p></div></div>
    <div className="scanner-layout"><section className="panel">
      <div className="scan-area">{preview ? <img src={preview} alt="Selected ingredient" /> : <><span className="scan-symbol"><ScanLine size={36} /></span><strong>Add an ingredient image</strong><small>Use your camera or choose a photo</small></>}</div>
      <div className="scan-actions"><label className="button secondary upload-label"><Camera size={17} /> Camera<input type="file" accept="image/*" capture="environment" onChange={e => choose(e.target.files?.[0])} /></label>
        <label className="button secondary upload-label"><Upload size={17} /> Upload image<input type="file" accept="image/*" onChange={e => choose(e.target.files?.[0])} /></label>
        <button className="button primary" disabled={!file || busy} onClick={() => void identify()}>{busy ? 'Identifying…' : 'Identify ingredient'} <ArrowRight size={16} /></button></div>
    </section><section className="panel"><h2>Recognition results</h2>
      {!status?.ingredient_model_ready && <p className="note">Groq ingredient recognition is not configured. Add the API key to the backend settings to enable scanning.</p>}
      {!results && !message && <p className="muted">The most likely matches will appear here after identification.</p>}
      {results?.length === 0 && <p className="note">The image did not match a supported ingredient confidently. Try one ingredient close-up in good light, or confirm it from the package.</p>}
      {message && <p className="note">{message}</p>}
      {results?.map((r, n) => <div className="ingredient" key={r.label}><div className="ingredient-recognition"><span>{n === 0 ? 'Best match · ' : ''}{r.label}</span>
        {isPowder(r) && r.visual_cue && <small className="powder-hint">Powder clue: {r.visual_cue}</small>}
        {!isPowder(r) && r.form && r.form !== 'unknown' && <small className="muted">Form: {r.form}</small>}
      </div><strong>{Math.round(r.confidence * 100)}%</strong></div>)}
      {results && <p className="muted">Scores are relative visual matches. For powders, the short clue describes visible texture and color.</p>}
      {!!status?.supported_ingredients?.length && <details className="scaled-list"><summary>Supported ingredients</summary><p className="muted">{status.supported_ingredients.join(', ')}</p></details>}
    </section></div>
  </>
}

function ImportModal({ close, completed }: { close: () => void; completed: (id: string) => Promise<void> }) {
  const [file, setFile] = useState<File | null>(null)
  const [sourceType, setSourceType] = useState<'video' | 'audio'>('video')
  const [title, setTitle] = useState('')
  const [tastePreferences, setTastePreferences] = useState('')
  const [targetServings, setTargetServings] = useState(4)
  const [job, setJob] = useState<Job | null>(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const done = useRef(false)
  useEffect(() => {
    if (!job || done.current) return
    let cancelled = false
    const timer = window.setTimeout(async () => {
      try {
        const next = await api<Job>('/jobs/' + job.id)
        if (cancelled) return
        if (next.status === 'completed' && next.recipe_id) { done.current = true; await completed(next.recipe_id) }
        else if (next.status === 'failed') { setMessage(next.error || 'Import failed.'); setBusy(false); setJob(null) }
        else setJob(next)
      } catch (e) { if (!cancelled) { setMessage((e as Error).message); setBusy(false); setJob(null) } }
    }, 2500)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [job, completed])
  async function submit(e: React.FormEvent) {
    e.preventDefault(); if (!file) return
    setBusy(true); setMessage(''); done.current = false
    const form = new FormData(); form.append(sourceType, file); form.append('title', title); form.append('taste_preferences', tastePreferences); form.append('target_servings', String(targetServings))
    try { setJob(await api<Job>(sourceType === 'video' ? '/recipes/import' : '/recipes/import-audio', { method: 'POST', body: form })) }
    catch (e) { setMessage((e as Error).message); setBusy(false) }
  }
  return <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget && !busy) close() }}>
    <div className="modal" role="dialog" aria-modal="true" aria-labelledby="import-title">
      <div className="panel-heading"><h2 id="import-title">Import a recipe</h2><button className="icon-button" onClick={close} aria-label="Close"><X size={20} /></button></div>
      <p className="muted">Import a cooking video or an audio recording. faster-whisper transcribes it locally, then Gemini builds a recipe for your serving count and taste preferences.</p>
      <form className="modal-form" onSubmit={submit}>
        <label>Recipe name<input required value={title} onChange={e => setTitle(e.target.value)} placeholder="e.g. Family chicken curry" /></label>
        <label>People to serve<input type="number" min="1" max="40" required value={targetServings} onChange={e => setTargetServings(Number(e.target.value))} /></label>
        <fieldset className="choice-field source-choice"><legend>Choose what to import</legend><div className="choice-pills">{([['video', 'Cooking video', FileVideo], ['audio', 'Audio recording', FileAudio]] as const).map(([value, label, Icon]) => <button type="button" key={value} className={'choice-pill' + (sourceType === value ? ' selected' : '')} aria-pressed={sourceType === value} onClick={() => { setSourceType(value); setFile(null); setMessage('') }}><Icon size={16} /> {label}</button>)}</div></fieldset>
        <label className="file-picker">{sourceType === 'video' ? 'Cooking video' : 'Audio recording'}<span className="file-picker-box"><Upload size={20} /><span><strong>{file ? file.name : `Choose a ${sourceType} file`}</strong><small>{file ? `${(file.size / 1024 / 1024).toFixed(1)} MB selected` : sourceType === 'video' ? 'MP4, WebM or MOV · up to 200 MB' : 'WAV, MP3, M4A, WebM, OGG or FLAC · up to 25 MB'}</small></span></span><input required type="file" accept={sourceType === 'video' ? 'video/mp4,video/webm,video/quicktime,.mp4,.webm,.mov' : 'audio/wav,audio/mpeg,audio/mp4,audio/webm,audio/ogg,audio/flac,.wav,.mp3,.m4a,.webm,.ogg,.flac'} onChange={e => {
          const selected = e.target.files?.[0] || null
          const sizeLimit = sourceType === 'video' ? 200 : 25
          if (selected && selected.size > sizeLimit * 1024 * 1024) { setFile(null); setMessage(`Choose a ${sourceType} smaller than ${sizeLimit} MB.`); return }
          setFile(selected); setMessage('')
        }} /></label>
        <label>Taste changes <span className="muted">(optional)</span><textarea value={tastePreferences} onChange={e => setTastePreferences(e.target.value)} placeholder="Less spicy, use less oil, keep the original flavor…" /></label>
        <p className="muted">faster-whisper transcribes the {sourceType} locally (the model downloads on first use). Your {sourceType} and generated recipe are saved in the recipe library.</p>
        {job && <div className="notice" role="status"><LoaderCircle className="spin" size={17} />{job.progress || ({ queued: `Upload received. Preparing the ${sourceType}…`, transcribing: `Transcribing the uploaded ${sourceType}…`, capturing_frames: 'Capturing screenshots for recipe analysis…', summarizing: 'The recipe agent is summarizing the transcript and screenshots…', building_recipe: 'Strands is preparing your serving-sized recipe…' } as Record<string, string>)[job.status] || 'Processing the recipe…'}</div>}
        {message && <div className="notice error">{message}</div>}
        <button className="button primary" disabled={busy || !file}>{busy ? <><LoaderCircle className="spin" size={17} /> Processing…</> : <>{sourceType === 'video' ? <FileVideo size={17} /> : <FileAudio size={17} />} Import recipe</>}</button>
      </form>
    </div>
  </div>
}

createRoot(document.getElementById('root')!).render(<App />)
