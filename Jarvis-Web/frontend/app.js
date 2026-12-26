'use strict';
// Discourage casual image saving while preserving image inspection clicks.
for (const eventName of ['contextmenu', 'dragstart']) {
  document.addEventListener(eventName, event => {
    if (event.target instanceof Element && event.target.closest('img, .image-wrapper')) {
      event.preventDefault();
    }
  }, {capture: true});
}
const $ = id => document.getElementById(id);
const TYPES = {
  object_missing: {label:'Object missing', tone:'missing', icon:'−'},
  new_object: {label:'New object', tone:'added', icon:'+'},
  object_returned: {label:'Object returned', tone:'returned', icon:'↩'},
  person_count_changed: {label:'People changed', tone:'people', icon:'◉'}
};
let currentRuns = [], selectedFolder = null, viewMode = 'original', followLatest = true;
let capturesConnected = false, monitorConnected = false, changesOnly = false;
let monitorLoading = false;
let inspectionKey='',inspectionData=null,inspectionLoading=false,inspectionError='',selectedObjectId=null,inspectionTicket=0,hitTicket=0,overlapIds=[],inspectorSignature='';
let gapDetectionIds=[],gapResults=[],gapError='',gapPending=false,gapTicket=0,gapClickTicket=0,gapHoverId=null,gapHoverPair=null,gapTableSignature='';
let captureRequest = 0;
let lastMonitorCheck = null, monitorStateAvailable = false, failedImage = null;
let configuredMaskCategories = [], maskSourceAvailable = false;
let excludedMaskCategories = new Set();
try {const saved=JSON.parse(localStorage.getItem('jarvis-hidden-mask-categories')||'[]');if(Array.isArray(saved))excludedMaskCategories=new Set(saved.filter(value=>typeof value==='string'));} catch {}
const selectedRun = () => currentRuns.find(run => run.folder === selectedFolder);
const visibleRuns = () => changesOnly ? currentRuns.filter(r => (Array.isArray(r.change_log?.changes) && r.change_log.changes.length)||hasPaperFlag(r)) : currentRuns;
const el = (tag, className, text) => {const node=document.createElement(tag); if(className)node.className=className; if(text!==undefined)node.textContent=text; return node;};
function captureDate(run) {
  if (!run) return null;
  if (run.captured_at) {const date=new Date(run.captured_at); if(!isNaN(date))return date;}
  const m=/^(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})/.exec(run.folder || '');
  return m ? new Date(+m[1],+m[2]-1,+m[3],+m[4],+m[5],+m[6]) : null;
}
function dateText(date, options) {return date && !isNaN(date) ? date.toLocaleString(undefined,options) : 'Time unavailable';}
function captureText(run) {return dateText(captureDate(run),{month:'short',day:'numeric',year:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit'});}
function safeImage(url) {return typeof url==='string' && url.startsWith('/runs/') && !url.startsWith('//') ? url : null;}
function normalizeRun(run) {
  return {...run, original:safeImage(run.original),overlay:safeImage(run.overlay)};
}
function typeInfo(type) {return TYPES[type] || {label:'Observation',tone:'added',icon:'·'};}
function categoryLabel(category) {return category==='mac mini'?'Mac mini':category.replaceAll('_',' ');}
function maskCategories(run=selectedRun()) {return [...new Set([...configuredMaskCategories,...(Array.isArray(run?.mask_categories)?run.mask_categories:[])])];}
function imageForRun(run, mode=viewMode) {
  if(!run)return null;
  if(mode==='original')return run.original;
  const categories=maskCategories(run).filter(category=>!excludedMaskCategories.has(category));
  const hidden=(run.mask_categories?.length?run.mask_categories:configuredMaskCategories).some(category=>excludedMaskCategories.has(category));
  if(!categories.length && maskCategories(run).length)return run.original;
  if(!hidden)return run.mask_filterable?filteredMaskUrl(run,categories):run.overlay;
  if(!categories.length || !run.mask_filterable)return run.original;
  return filteredMaskUrl(run,categories);
}
function filteredMaskUrl(run,categories) {const query=new URLSearchParams({privacy:'unblurred-v1',render:'category-labels-v3'});if(!categories.length)query.append('categories','');else for(const category of categories)query.append('categories',category);return `/api/overlay/${encodeURIComponent(run.folder)}?${query}`;}
function saveMaskSelection() {try{localStorage.setItem('jarvis-hidden-mask-categories',JSON.stringify([...excludedMaskCategories]));}catch{}failedImage=null;viewMode='overlay';renderDisplay();renderGallery();}
function hasPaperFlag(run) {return run?.scheduled_checks?.some(check=>check.id==='paper'&&check.status==='flagged')||false;}
function paperCheckText(run) {
  if(!run)return 'Choose a capture to see its paper check.';
  const check=run.scheduled_checks?.find(value=>value.id==='paper');
  if(!check)return 'No scheduled paper check was recorded for this capture.';
  if(check.status==='unavailable')return 'Paper check unavailable. This capture was not checked.';
  if(!check.active)return check.reason==='before_activation'?'This photo predates scheduled paper checks.':'Paper check inactive · outside class periods.';
  if(check.status==='flagged')return `Paper check active · ${check.period} · ${check.detection_count} possible ${check.detection_count===1?'sheet':'sheets'} of paper. Review the detection overlay.`;
  return `Paper check active · ${check.period} · Nothing flagged for review.`;
}
async function fetchObjectRules() {
  const target=$('paper-rule-now');
  try {
    const response=await fetch('/api/object-rules',{cache:'no-store',signal:AbortSignal.timeout(8000)});
    if(!response.ok)throw Error();
    const data=await response.json(),check=data.checks?.find(value=>value.id==='paper');
    target.textContent=!check||check.status==='unavailable'?'Paper schedule unavailable.':check.active?`Paper checks are enabled now · ${check.period} · Pacific time.`:'Paper checks are off outside class periods · Pacific time.';
  } catch {target.textContent='Paper schedule unavailable. Retrying automatically.';}
}

function renderMaskControls(run) {
  const container=$('mask-category-list'), focusedCategory=document.activeElement?.dataset?.maskCategory;
  container.replaceChildren();const categories=maskCategories(run);
  for(const category of categories){
    const label=el('label','mask-category'), input=el('input');input.type='checkbox';input.value=category;input.dataset.maskCategory=category;input.checked=!excludedMaskCategories.has(category);
    const name=el('span','',categoryLabel(category));
    const notChecked=category==='paper'&&!run?.scheduled_checks?.some(check=>check.id==='paper'&&check.active);
    const count=el('small','',notChecked?'—':String(run?.category_counts?.[category]??0));count.setAttribute('aria-label',notChecked?'Paper was not checked in this capture':`${run?.category_counts?.[category]??0} masks in selected capture`);
    input.onchange=()=>{if(input.checked)excludedMaskCategories.delete(category);else excludedMaskCategories.add(category);saveMaskSelection();};label.append(input,name,count);container.append(label);
  }
  if(focusedCategory)Array.from(container.querySelectorAll('input')).find(input=>input.value===focusedCategory)?.focus({preventScroll:true});
  $('masks-all').disabled=!categories.length;$('masks-none').disabled=!categories.length;
  $('mask-source').textContent=maskSourceAvailable?'Categories from SAM3’s detection prompts.':categories.length?'SAM3 settings unavailable; using this capture’s saved categories.':'No SAM3 category list is available for this capture.';
  const selected=categories.filter(category=>!excludedMaskCategories.has(category));
  const maskCount=selected.reduce((sum,category)=>sum+(run?.category_counts?.[category]||0),0);
  const partial=categories.some(category=>excludedMaskCategories.has(category));
  $('mask-summary').textContent=!run?'Choose a capture to inspect its masks.':!run.mask_filterable?(partial?'Individual masks are unavailable for this older capture. Showing the original when categories are hidden.':'Saved combined overlay only · individual category counts are unavailable for this capture.'):`${selected.length} of ${categories.length} categories selected · ${maskCount} masks${viewMode==='original'?' · original view':''}`;
  if($('image-dialog').open){const url=displayImageUrl(run);if(url)$('expanded-image').src=url;}
}
async function fetchMaskCategories() {
  try{const response=await fetch('/api/mask-categories',{cache:'no-store',signal:AbortSignal.timeout(8000)});if(!response.ok)throw Error();const data=await response.json();configuredMaskCategories=Array.isArray(data.categories)?data.categories.filter(c=>typeof c==='string'):[];maskSourceAvailable=!!data.source_available;}
  catch{maskSourceAvailable=false;}
  renderDisplay();renderGallery();
}
function setView(mode) {selectedObjectId=null;inspectionError='';overlapIds=[];viewMode=mode; failedImage=null; renderDisplay();renderGallery();}
function selectCapture(folder) {
  if(folder!==selectedFolder)clearGapPair();
  selectedFolder=folder;followLatest=false;failedImage=null;
  renderDisplay();renderGallery();
}
function clearGapPair() {gapDetectionIds=[];gapResults=[];gapError='';gapPending=false;gapHoverPair=null;gapTicket++;gapClickTicket++;}
function renderSelectedChanges(run) {
  const container=$('selected-changes');container.replaceChildren();
  const changes=run?.change_log?.changes;
  if(!run){container.textContent='Select a capture to inspect its changes.';return;}
  if(!Array.isArray(changes)){container.textContent='This capture has no recorded change analysis.';return;}
  if(!changes.length){container.textContent='No confirmed changes recorded for this capture.';return;}
  for(const event of changes){const type=typeInfo(event.event);container.append(el('span','change-line '+type.tone,`${type.icon} ${event.message || type.label}`));}
}
function visibleDetections() {
  return inspectionData&&inspectionData.run_id===selectedRun()?.folder?inspectionData.detections.filter(item=>!excludedMaskCategories.has(item.category)):[];
}
function selectedObject() {return visibleDetections().find(item=>item.id===selectedObjectId);}
function displayImageUrl(run) {
  const item=run?.folder===selectedRun()?.folder?selectedObject():null;
  return item?`/api/detections/${encodeURIComponent(run.folder)}/${item.id}/highlight?privacy=unblurred-v1&render=translucent-thin-v3`:imageForRun(run);
}
async function loadInspection(run) {
  const key=run?run.folder+':'+String(run.mask_filterable):'none';
  if(key===inspectionKey)return;
  inspectionKey=key;inspectionData=null;inspectionError='';selectedObjectId=null;overlapIds=[];inspectorSignature='';hitTicket++;
  const ticket=++inspectionTicket;
  if(!run){inspectionLoading=false;return;}
  inspectionLoading=true;
  try{
    const response=await fetch(`/api/detections/${encodeURIComponent(run.folder)}`,{cache:'no-store',signal:AbortSignal.timeout(8000)});
    if(!response.ok)throw Error(response.status===409?'Individual masks are unavailable for this older picture.':'Saved detections could not be loaded.');
    const data=await response.json();
    if(ticket!==inspectionTicket)return;
    if(!Array.isArray(data.detections)||data.run_id!==run.folder||!(data.width>0&&data.height>0))throw Error('Invalid detection data.');
    inspectionData=data;
  }catch(error){if(ticket===inspectionTicket){inspectionError=error.message;if(!error.message.includes('older picture'))inspectionKey='';}}
  finally{if(ticket===inspectionTicket){inspectionLoading=false;renderInspector();renderDepthChecker();}}
}
function chooseObject(id) {
  const item=visibleDetections().find(item=>item.id===id&&item.mask_available);if(!item)return;
  hitTicket++;selectedObjectId=id;inspectionError='';followLatest=false;failedImage=null;
  if(!overlapIds.includes(id))overlapIds=[];
  renderDisplay();
  Array.from($('detection-list').querySelectorAll('button[data-detection-id]')).find(button=>button.dataset.detectionId===String(id))?.focus({preventScroll:true});
}
function navigateObject(step) {
  const items=visibleDetections().filter(item=>item.mask_available);
  if(!items.length)return;
  const index=items.findIndex(item=>item.id===selectedObjectId);
  const next=items[index<0?(step>0?0:items.length-1):(index+step+items.length)%items.length];
  const focusInList=$('detection-list').contains(document.activeElement);
  chooseObject(next.id);
  const button=Array.from($('detection-list').querySelectorAll('button[data-detection-id]')).find(value=>value.dataset.detectionId===String(next.id));
  if(focusInList)button?.focus({preventScroll:true});
  button?.scrollIntoView({block:'nearest',inline:'nearest'});
}
window.addEventListener('keydown',event=>{
  if(event.defaultPrevented||event.altKey||event.ctrlKey||event.metaKey||event.shiftKey)return;
  if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight')return;
  const target=event.target;
  if(target?.isContentEditable||target?.closest?.('input,textarea,select,[role="textbox"],[role="slider"],[role="spinbutton"],[role="combobox"]')||document.querySelector('dialog[open]'))return;
  const inInspector=!!target?.closest?.('.object-inspector');
  if(!inInspector&&!selectedObject())return;
  if(!visibleDetections().some(item=>item.mask_available))return;
  event.preventDefault();navigateObject(event.key==='ArrowRight'?1:-1);
});
function renderInspector() {
  const items=visibleDetections(), item=selectedObject(),run=selectedRun();
  const ready=!!inspectionData&&inspectionData.run_id===run?.folder;
  $('featured-image').classList.toggle('inspectable',ready&&items.some(value=>value.mask_available));
  $('object-click-hint').textContent=inspectionLoading?'Loading object inspection…':!run?'Choose a picture to inspect its objects.':!ready?'Object inspection unavailable for this picture.':!items.length?'No detections in the selected categories.':!items.some(value=>value.mask_available)?'The individual masks for these detections are unavailable.':'Click an object in the picture to inspect its mask.';
  $('clear-object').hidden=!item;$('object-detail').hidden=!item;
  if(item){
    $('object-name').textContent=categoryLabel(item.category)+' '+item.number;
    $('object-score').textContent=Number.isFinite(item.score)?`Detection score ${(item.score*100).toFixed(1)}%`:'Detection score unavailable';
    $('object-capture-time').textContent=captureText(run);
  }
  let message=`${items.length} detections in the selected categories. Choose an object below or click the picture.`;
  if(inspectionLoading)message='Loading saved detections…';
  else if(inspectionError)message=inspectionError;
  else if(!run)message='Choose a picture to inspect its objects.';
  else if(!ready)message='Individual detections are unavailable.';
  else if(overlapIds.length>1)message=`${overlapIds.length} masks overlap at this point. Choose another object below to inspect it.`;
  else if(item)message='Selected mask highlighted; the rest of the picture is dimmed.';
  $('object-inspect-message').textContent=message;
  const signature=JSON.stringify([inspectionData,Array.from(excludedMaskCategories),selectedObjectId,overlapIds]);
  if(signature===inspectorSignature)return;inspectorSignature=signature;
  const focused=document.activeElement?.dataset?.detectionId,list=$('detection-list');list.replaceChildren();
  for(const value of items){
    const button=el('button','detection-choice'+(overlapIds.includes(value.id)?' at-click':''));button.type='button';button.dataset.detectionId=String(value.id);
    button.setAttribute('aria-pressed',String(value.id===selectedObjectId));button.disabled=!value.mask_available;
    button.setAttribute('aria-label',`Inspect ${categoryLabel(value.category)} ${value.number}${value.mask_available?'':' · mask unavailable'}`);
    button.append(el('span','',categoryLabel(value.category)+' '+value.number),el('small','',Number.isFinite(value.score)?(value.score*100).toFixed(1)+'%':'—'));
    button.onclick=()=>chooseObject(value.id);list.append(button);
  }
  if(focused)Array.from(list.querySelectorAll('button[data-detection-id]')).find(button=>button.dataset.detectionId===focused)?.focus({preventScroll:true});
}

// ---- Depth checker settings: every number the Depth checker uses is defined here once. ----
// Colors, line widths and opacities are CSS custom properties on .depth-checker-panel in style.css.
// The camera's diagonal FOV is not set here: the depth service saves it with each capture
// (DIAGONAL_FOV_DEGREES in depth_service.py) and the page shows the value it gets back.
const MAX_PICKS = 5; // most objects that can be picked at once
const MIN_PICKS = 2; // a gap needs two objects
// Pick colors: the first pick is the base and each later pick is PICK_STEP further around the color wheel
// (5%, 10%, 15%, 20%). Hue, because 5% lightness steps of one color looked too alike when outlines overlap.
const PICK_BASE = {hue:215, saturation:100, lightness:70}; // light blue, in HSL degrees and percents
const PICK_STEP = .05; // 5% of the color wheel per pick
const PICK_DIRECTION = -1; // -1 goes from blue toward green; 1 would go toward purple, which is harder to read
const HUE_CIRCLE = 360; // degrees in the whole color wheel
const MAX_LINES_AT_ONCE = 3; // with more pairs than this, only the pair pointed at in the table gets a line
const GAP_TIMEOUT_MS = 60000; // longest wait for one distance measurement
const PICK_CLICK_TIMEOUT_MS = 8000; // longest wait to find which object was clicked
const CM_PER_METER = 100; // gaps under one meter are shown in centimeters
const PHOTO_SHAPE_TOLERANCE = .01; // allowed width/height ratio difference between the photo and its detections
// Labels drawn on the photo, in screen pixels so they stay the same size when the photo is resized.
const BUBBLE_RADIUS = 11;
const BUBBLE_OFFSET = 4; // space between a bubble and the top of the person
const BUBBLE_FONT_SIZE = 12;
const DISTANCE_FONT_SIZE = 13;
const DISTANCE_CHAR_WIDTH = 8; // estimated width of one character, used to size the label's box
const DISTANCE_PADDING = 14; // total left + right space inside the label
const DISTANCE_HEIGHT = 22;
const DISTANCE_CORNER = 4; // rounded corner of the label
// ---- End of Depth checker settings ----

// Shade for the Nth pick (1 = first). Each pick moves the base hue one more PICK_STEP around the color wheel.
function pickColor(pick) {
  const hue=(PICK_BASE.hue+PICK_DIRECTION*PICK_STEP*(pick-1)*HUE_CIRCLE+HUE_CIRCLE)%HUE_CIRCLE;
  return `hsl(${Math.round(hue)} ${PICK_BASE.saturation}% ${PICK_BASE.lightness}%)`;
}
// The picks after clicking an object: removes it if picked, adds it if there is room, or null when full.
function picksAfterToggle(picks,id) {
  if(picks.includes(id))return picks.filter(value=>value!==id);
  return picks.length>=MAX_PICKS?null:[...picks,id];
}
// Every pair of picks, in pick order: [a,b,c] gives [a,b],[a,c],[b,c].
function pickPairs(picks) {return picks.flatMap((first,index)=>picks.slice(index+1).map(second=>[first,second]));}
function pairKey(pair) {return pair.join(':');}
function gapAmount(meters) {return meters>=1?`${meters.toFixed(2)} m`:`${(meters*CM_PER_METER).toFixed(1)} cm`;}

function renderGapTool() {
  const status=$('gap-status'),measure=$('gap-measure'),picked=gapDetectionIds.length,pairs=pickPairs(gapDetectionIds);
  const measured=gapResults.filter(result=>!result.error);
  $('gap-clear').hidden=!picked;
  measure.disabled=picked<MIN_PICKS||gapPending;
  measure.textContent=gapPending?'Measuring…':pairs.length>1?`Measure ${pairs.length} gaps`:'Measure gap';
  status.dataset.error=String(!!gapError);
  if(gapPending)status.textContent='Calculating the visible 3D surface separation…'+(pairs.length>1?` ${gapResults.length} of ${pairs.length} pairs done.`:'');
  else if(gapError)status.textContent=gapError;
  else if(measured.length&&pairs.length===1)status.textContent=`Estimated surface gap: ${gapAmount(measured[0].gap_m)} · assumes ${measured[0].diagonal_fov_degrees}° diagonal FOV.`;
  else if(measured.length)status.textContent=`Estimated surface gaps: ${measured.length} of ${pairs.length} pairs measured · assumes ${measured[0].diagonal_fov_degrees}° diagonal FOV.`;
  else status.textContent=`${picked} selected. Choose ${MIN_PICKS} to ${MAX_PICKS} objects.`;
  renderGapTable(pairs);
  renderDepthOverlay();
}

// Pair distances for three or more picks. Pointing at a row (or tapping it) shows that pair's line on the photo.
function renderGapTable(pairs) {
  const table=$('gap-table'),body=$('gap-table-body');
  const items=new Map((inspectionData?.detections||[]).map(item=>[item.id,item]));
  const show=pairs.length>1&&gapDetectionIds.every(id=>items.has(id));
  const signature=show?JSON.stringify([inspectionData.run_id,pairs,gapResults,gapPending]):'';
  table.hidden=!show;
  if(signature===gapTableSignature)return; // the page refreshes itself; keep the row being pointed at
  gapTableSignature=signature;
  const focused=document.activeElement?.dataset?.gapPair;
  body.replaceChildren();
  if(!show)return;
  // Numbers restart for each category, so add the category when the picks are not all the same kind.
  const sameKind=new Set(gapDetectionIds.map(id=>items.get(id).category)).size===1;
  const name=id=>`${categoryLabel(items.get(id).category)} ${items.get(id).number}`;
  const chip=id=>{
    const node=el('span','gap-chip',sameKind?String(items.get(id).number):name(id));
    node.style.setProperty('--pick',pickColor(gapDetectionIds.indexOf(id)+1));return node;
  };
  for(const pair of pairs){
    const key=pairKey(pair),result=gapResults.find(value=>pairKey(value.pair)===key);
    const row=el('tr'),pairCell=el('td'),button=el('button','gap-pair');
    button.type='button';button.dataset.gapPair=key;button.setAttribute('aria-label',`Show the line from ${name(pair[0])} to ${name(pair[1])}`);
    button.append(chip(pair[0]),el('span','','↔'),chip(pair[1]));pairCell.append(button);
    const point=()=>{gapHoverPair=key;renderDepthOverlay();},unpoint=()=>{if(gapHoverPair===key){gapHoverPair=null;renderDepthOverlay();}};
    row.onmouseenter=button.onfocus=button.onclick=point;row.onmouseleave=button.onblur=unpoint;
    const distance=el('td','',!result?'—':result.error?'Not available':gapAmount(result.gap_m));
    if(result?.error)distance.title=result.error;
    row.append(pairCell,distance);body.append(row);
  }
  if(focused)Array.from(body.querySelectorAll('button')).find(button=>button.dataset.gapPair===focused)?.focus({preventScroll:true});
}

function toggleGapObject(id) {
  const items=inspectionData?.run_id===selectedRun()?.folder?inspectionData.detections:[];
  if(!items.some(item=>item.id===id&&item.mask_available))return;
  const picks=picksAfterToggle(gapDetectionIds,id);
  if(!picks){gapError=`Only ${MAX_PICKS} objects can be selected.`;renderDepthChecker();return;}
  clearGapPair();gapDetectionIds=picks;renderDepthChecker();
}

async function requestGap(folder,pair) {
  const response=await fetch(`/api/depth-gap/${encodeURIComponent(folder)}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({detection_ids:pair}),cache:'no-store',signal:AbortSignal.timeout(GAP_TIMEOUT_MS)});
  let data;
  try{data=await response.json();}
  catch{throw Error(`Depth service returned a non-JSON response (HTTP ${response.status}).`);}
  if(!response.ok)throw Error(data.detail||'The surface gap could not be measured.');
  return data;
}

// Measures every pair of picks, one request at a time so the server is never flooded.
// Changing the picks or the capture changes gapTicket, so late answers are dropped.
async function measureGap() {
  const run=selectedRun(),pairs=pickPairs(gapDetectionIds);if(!run||!pairs.length)return;
  const ticket=++gapTicket,current=()=>ticket===gapTicket&&run.folder===selectedRun()?.folder;
  gapPending=true;gapError='';gapResults=[];renderGapTool();
  try{
    for(const pair of pairs){
      let result;
      try{result={...await requestGap(run.folder,pair),pair};}
      catch(error){if(error.name==='TimeoutError')throw error;result={pair,error:error.message};}
      if(!current())return;
      gapResults=[...gapResults,result];renderGapTool();
    }
    gapError=gapResults.every(result=>result.error)?gapResults[0].error:'';
  }catch(error){if(current())gapError=error.name==='TimeoutError'?'Depth measurement timed out. Try again after depth processing finishes.':error.message;}
  finally{if(ticket===gapTicket){gapPending=false;renderGapTool();}}
}

function renderDepthChecker() {
  const run=selectedRun(),data=inspectionData?.run_id===run?.folder?inspectionData:null;
  $('depth-capture-label').textContent=run?captureText(run):'No capture selected';
  const image=$('depth-checker-image'),empty=$('depth-checker-empty');
  const categories=Array.isArray(run?.mask_categories)?run.mask_categories:[];
  const url=run?(run.mask_filterable?filteredMaskUrl(run,categories):run.overlay):null;
  image.hidden=!url;empty.hidden=!!url;
  if(url&&image.getAttribute('src')!==url)image.src=url;
  empty.querySelector('h3').textContent=!run?'No capture selected':inspectionLoading?'Loading detections…':'Object masks unavailable';
  empty.querySelector('p').textContent=!run?'Choose a picture in the archive.':inspectionLoading?'':'This capture has no individual SAM3 masks.';
  const list=$('depth-object-list'),focused=document.activeElement?.dataset?.depthObjectId;
  list.replaceChildren();
  const items=data?.detections.filter(item=>item.mask_available)||[];
  $('depth-object-empty').hidden=items.length>0||inspectionLoading||!run;
  $('depth-object-empty').textContent=inspectionError||'No individual SAM3 object masks are available for this capture.';
  for(const item of items){
    const button=el('button','depth-object-choice',`${item.category.replaceAll('_',' ')} ${item.number}`);
    button.type='button';button.dataset.depthObjectId=String(item.id);button.setAttribute('aria-pressed',String(gapDetectionIds.includes(item.id)));
    // --pick gives the button the same shade as its outline and bubble in the photo.
    const pick=gapDetectionIds.indexOf(item.id)+1;if(pick){button.dataset.pick=String(pick);button.style.setProperty('--pick',pickColor(pick));}
    button.onmouseenter=button.onfocus=()=>{gapHoverId=item.id;renderDepthOverlay();};
    button.onmouseleave=button.onblur=()=>{if(gapHoverId===item.id){gapHoverId=null;renderDepthOverlay();}};
    button.onclick=()=>toggleGapObject(item.id);list.append(button);
  }
  if(focused)Array.from(list.querySelectorAll('button[data-depth-object-id]')).find(button=>button.dataset.depthObjectId===focused)?.focus({preventScroll:true});
  renderGapTool();
}

// Draws the picks over the depth checker photo. Coordinates are picture pixels from
// /api/detections, so the SVG viewBox lines up with the photo at any size.
function detectionPath(item) {
  const [x0,y0,x1,y1]=item.box;
  const shapes=Array.isArray(item.outline)&&item.outline.length?item.outline:[[[x0,y0],[x1,y0],[x1,y1],[x0,y1]]];
  return shapes.map(points=>'M'+points.map(([x,y])=>`${x} ${y}`).join('L')+'Z').join('');
}
function boxCenter(item) {return [(item.box[0]+item.box[2])/2,(item.box[1]+item.box[3])/2];}
// Bubble centers above each pick, moved sideways when people overlap so no bubble hides another.
function bubblePositions(items,width,px) {
  const r=BUBBLE_RADIUS*px,offset=BUBBLE_OFFSET*px,step=2*r+offset,placed=[];
  for(const item of items){
    const clamp=x=>Math.min(Math.max(x,r),width-r);
    const above=item.box[1]-r-offset,y=above>=r?above:item.box[1]+r+offset,center=boxCenter(item)[0];
    const free=x=>placed.every(other=>Math.hypot(other.x-x,other.y-y)>=2*r);
    // Try the center first, then one step right, one left, two right, and so on.
    const tries=items.flatMap((_,index)=>[center+index*step,center-index*step]).map(clamp);
    placed.push({x:tries.find(free)??clamp(center),y});
  }
  return placed;
}
function renderDepthOverlay() {
  const svg=$('depth-overlay'),image=$('depth-checker-image'),run=selectedRun();
  const data=inspectionData?.run_id===run?.folder?inspectionData:null;
  svg.replaceChildren();
  // Only draw once this capture's photo has loaded, so outlines never sit on the previous photo.
  const rect=image.getBoundingClientRect(),scale=data?Math.min(rect.width/data.width,rect.height/data.height):0;
  const ready=data&&!image.hidden&&image.complete&&image.naturalWidth>0&&scale>0&&Math.abs(image.naturalWidth/image.naturalHeight-data.width/data.height)<PHOTO_SHAPE_TOLERANCE;
  svg.toggleAttribute('hidden',!ready);
  if(!ready)return;
  svg.setAttribute('viewBox',`0 0 ${data.width} ${data.height}`);
  const px=1/scale; // one screen pixel in picture pixels: keeps labels the same size on screen
  const byId=new Map(data.detections.map(item=>[item.id,item]));
  const picks=gapDetectionIds.map(id=>byId.get(id)).filter(Boolean);
  const hover=gapDetectionIds.includes(gapHoverId)?null:byId.get(gapHoverId);
  const defs=svgNode('defs');svg.append(defs);
  if(picks.length){
    const cutout=svgNode('mask',{id:'depth-pick-cutout'});
    cutout.append(svgNode('rect',{width:data.width,height:data.height,fill:'white'}),...picks.map(item=>svgNode('path',{d:detectionPath(item),fill:'black'})));
    defs.append(cutout);
    svg.append(svgNode('rect',{class:'depth-dim',width:data.width,height:data.height,mask:'url(#depth-pick-cutout)'}));
  }
  if(hover)svg.append(svgNode('path',{class:'depth-hover',d:detectionPath(hover)}));
  picks.forEach((item,index)=>{
    const group=svgNode('g',{class:'depth-pick'}),d=detectionPath(item);
    group.style.setProperty('--pick',pickColor(index+1));
    group.append(...['depth-pick-glow','depth-pick-edge','depth-pick-outline'].map(name=>svgNode('path',{class:name,d})));
    svg.append(group);
  });
  // With many picks the lines would cover the photo, so only the pair pointed at in the table is drawn.
  const pairs=pickPairs(picks.map(item=>item.id)),pointed=pairs.filter(pair=>pairKey(pair)===gapHoverPair);
  const lines=pointed.length?pointed:pairs.length<=MAX_LINES_AT_ONCE?pairs:[];
  const labels=[];
  lines.forEach((pair,index)=>{
    const [start,end]=pair.map(id=>boxCenter(byId.get(id))),ends={x1:start[0],y1:start[1],x2:end[0],y2:end[1]};
    // The line fades from the first person's shade to the second's.
    const gradient=svgNode('linearGradient',{id:`depth-link-${index}`,gradientUnits:'userSpaceOnUse',...ends});
    pair.forEach((id,side)=>gradient.append(svgNode('stop',{offset:side,'stop-color':pickColor(gapDetectionIds.indexOf(id)+1)})));
    defs.append(gradient);
    const result=gapResults.find(value=>!value.error&&pairKey(value.pair)===pairKey(pair)),measured=result?' measured':'';
    svg.append(svgNode('line',{class:'depth-link-edge'+measured,...ends}),svgNode('line',{class:'depth-link'+measured,stroke:`url(#depth-link-${index})`,...ends}));
    if(!result||lines.length>1)return; // with several lines the distances are in the table
    const label=gapAmount(result.gap_m),x=(start[0]+end[0])/2,y=(start[1]+end[1])/2;
    const width=(label.length*DISTANCE_CHAR_WIDTH+DISTANCE_PADDING)*px,height=DISTANCE_HEIGHT*px,tag=svgNode('g',{class:'depth-distance'});
    tag.append(svgNode('rect',{x:x-width/2,y:y-height/2,width,height,rx:DISTANCE_CORNER*px}),svgNode('text',{x,y,'font-size':DISTANCE_FONT_SIZE*px},label));
    labels.push(tag);
  });
  // Bubbles go on top of every outline and line so the numbers can always be read.
  bubblePositions(picks,data.width,px).forEach(({x,y},index)=>{
    const group=svgNode('g',{class:'depth-pick'});
    group.style.setProperty('--pick',pickColor(index+1));
    group.append(svgNode('circle',{class:'depth-bubble',cx:x,cy:y,r:BUBBLE_RADIUS*px}),svgNode('text',{class:'depth-bubble-text',x,y,'font-size':BUBBLE_FONT_SIZE*px},String(picks[index].number)));
    svg.append(group);
  });
  svg.append(...labels);
}
$('depth-checker-image').addEventListener('load',renderDepthOverlay);
if('ResizeObserver' in window)new ResizeObserver(()=>renderDepthOverlay()).observe($('depth-checker-image'));

async function selectDepthObjectAt(event) {
  const run=selectedRun(),data=inspectionData;
  if(!run||data?.run_id!==run.folder||!data.detections.some(item=>item.mask_available))return;
  const box=event.currentTarget.getBoundingClientRect(),scale=Math.min(box.width/data.width,box.height/data.height);
  const x=Math.floor((event.clientX-box.left-(box.width-data.width*scale)/2)/scale);
  const y=Math.floor((event.clientY-box.top-(box.height-data.height*scale)/2)/scale);
  if(x<0||y<0||x>=data.width||y>=data.height)return;
  const query=new URLSearchParams({x:String(x),y:String(y)});
  for(const category of new Set(data.detections.filter(item=>item.mask_available).map(item=>item.category)))query.append('categories',category);
  const ticket=++gapClickTicket;gapError='';renderGapTool(); // its own ticket, so a missed click does not cancel a measurement
  try{
    const response=await fetch(`/api/detections/${encodeURIComponent(run.folder)}/hit?${query}`,{cache:'no-store',signal:AbortSignal.timeout(PICK_CLICK_TIMEOUT_MS)});
    if(!response.ok)throw Error('The selected mask could not be located.');
    const hit=await response.json();
    if(ticket!==gapClickTicket||run.folder!==selectedRun()?.folder)return;
    if(hit.selected_id===null)gapError='No detected object at that point.';
    else toggleGapObject(hit.selected_id);
  }catch(error){if(ticket===gapClickTicket)gapError=error.message;}
  finally{if(ticket===gapClickTicket)renderDepthChecker();}
}

function renderDisplay() {
  const run=selectedRun();loadInspection(run);
  if(selectedObjectId!==null&&!visibleDetections().some(item=>item.id===selectedObjectId))selectedObjectId=null;
  overlapIds=overlapIds.filter(id=>visibleDetections().some(item=>item.id===id));
  const img=$('featured-image'), url=displayImageUrl(run);
  const unavailable=!url || failedImage===url;
  img.hidden=unavailable;$('empty-state').hidden=!unavailable;$('frame-label').hidden=unavailable;
  if(url && img.getAttribute('src')!==url)img.src=url;
  $('empty-state').querySelector('h3').textContent=failedImage===url && url ? 'Image could not load' : run ? 'This view is unavailable' : capturesConnected ? 'No captures on this day' : 'Connecting to the archive';
  $('empty-state').querySelector('p').textContent=run ? 'Choose another view or capture.' : capturesConnected ? 'Choose another date in Daily captures to browse saved frames.' : 'Waiting for the capture archive connection.';
  $('frame-label').textContent=selectedObject()?`INSPECTING ${selectedObject().category.toUpperCase()} ${selectedObject().number}`:viewMode==='original'?'ORIGINAL FRAME':!maskCategories(run).some(c=>!excludedMaskCategories.has(c))?'NO MASKS SELECTED':url===run?.original?'ORIGINAL · MASKS UNAVAILABLE':'DETECTION OVERLAY';
  $('original-btn').setAttribute('aria-pressed',String(viewMode==='original'));
  $('overlay-btn').setAttribute('aria-pressed',String(viewMode==='overlay'));
  $('image-timestamp').textContent=run?captureText(run)+(run.captured_at?'':' · camera local time'):'No frame selected';
  const list=visibleRuns(), index=list.findIndex(r=>r.folder===selectedFolder);
  $('frame-position').textContent=`${String(index+1).padStart(2,'0')} / ${String(list.length).padStart(2,'0')}`;
  $('prev-btn').disabled=index<=0;$('next-btn').disabled=index<0||index>=list.length-1;
  $('expand-btn').disabled=unavailable;
  $('latest-btn').textContent=followLatest?'Following latest ↗':'Follow latest ↗';
  $('latest-btn').setAttribute('aria-pressed',String(followLatest));
  renderSelectedChanges(run);
  $('paper-check-status').textContent=paperCheckText(run);
  renderMaskControls(run);
  renderInspector();
  renderDepthChecker();
}
function renderGallery() {
  const grid=$('image-grid'), focusedFolder=document.activeElement?.dataset?.folder;
  grid.replaceChildren();
  for(const run of visibleRuns()) {
    const card=el('button','capture-card');card.dataset.folder=run.folder;
    card.setAttribute('aria-pressed',String(run.folder===selectedFolder));
    card.setAttribute('aria-label',`Inspect capture ${captureText(run)}`);
    const img=el('img');img.draggable=false;img.src=imageForRun(run)||run.original||run.overlay;img.alt='';img.loading='lazy';
    const info=el('span','capture-info');
    info.append(el('strong','',dateText(captureDate(run),{hour:'numeric',minute:'2-digit',second:'2-digit'})),el('small','',dateText(captureDate(run),{month:'short',day:'numeric',year:'numeric'})));
    if(run.folder===currentRuns[0]?.folder)info.append(el('small','new-tag','LATEST'));
    if(hasPaperFlag(run))info.append(el('small','new-tag','PAPER REVIEW'));
    const changes=run.change_log?.changes, count=Array.isArray(changes)?changes.length:null;
    const summary=el('span','capture-summary'+(count?' has-changes':''),hasPaperFlag(run)?'Possible paper · review capture':count===null?'Not analyzed':count===0?'No confirmed changes':`${count} recorded ${count===1?'change':'changes'} · inspect frame`);
    card.append(img,info,summary);card.onclick=()=>selectCapture(run.folder);grid.append(card);
  }
  if(focusedFolder){const card=Array.from(grid.children).find(c=>c.dataset.folder===focusedFolder);card?.focus({preventScroll:true});}
  $('capture-count').textContent=String(currentRuns.length).padStart(2,'0');
  $('capture-filter-count').textContent=`${visibleRuns().length} of ${currentRuns.length} captures on this day shown`;
  $('gallery-empty').hidden=visibleRuns().length>0;
  $('gallery-empty').textContent=changesOnly?'No captures with recorded changes on this day.':capturesConnected?'No pictures saved for this day.':'Capture archive unavailable. Retrying automatically.';
}
let selectedDay=null, roomToday=null, occupancyData=null, occupancySignature='', occupancyRequest=0;
let selectedObservationTime=null, followToday=true;
let graphTimeRange='school',observationCaptureRequest=0;
const SVG_NS='http://www.w3.org/2000/svg';
function svgNode(tag, attributes, text) {
  const node=document.createElementNS(SVG_NS,tag);
  for(const [key,value] of Object.entries(attributes||{}))node.setAttribute(key,String(value));
  if(text!==undefined)node.textContent=text;
  return node;
}
function roomTime(stamp, options={hour:'numeric',minute:'2-digit'}) {
  return new Date(stamp).toLocaleString(undefined,{...options,timeZone:occupancyData?.timezone||'UTC'});
}
function showObservation(point) {
  selectedObservationTime=point.time;
  for(const dot of $('occupancy-chart').querySelectorAll('.occupancy-observation'))dot.classList.toggle('selected',dot.dataset.observationTime===point.time);
  $('occupancy-readout').textContent=`${point.count} ${point.count===1?'person':'people'} observed at ${roomTime(point.time,{hour:'numeric',minute:'2-digit',second:'2-digit'})} · ${point.source==='capture'?'saved capture':'saved monitor event'}`;
}
async function openObservationCapture(point) {
  const request=++observationCaptureRequest,day=selectedDay;
  showObservation(point);
  if(!point.run_id)return;
  if(!currentRuns.some(run=>run.folder===point.run_id))await fetchRuns();
  if(request!==observationCaptureRequest||day!==selectedDay)return;
  const run=currentRuns.find(run=>run.folder===point.run_id);
  if(!run?.original){
    $('occupancy-readout').textContent+=' · The matching photo is currently unavailable.';
    return;
  }
  changesOnly=false;$('changes-filter').checked=false;
  selectedObjectId=null;inspectionError='';overlapIds=[];viewMode='original';
  selectCapture(point.run_id);
  const viewer=$('capture-viewer');
  viewer.focus({preventScroll:true});
  viewer.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'start'});
}
function renderObservationTable(points=graphPhotoObservations(occupancyData?.observations||[])) {
  const body=$('observations-body');body.replaceChildren();
  for(const point of points){
    const row=el('tr');row.append(el('td','',roomTime(point.time,{hour:'numeric',minute:'2-digit',second:'2-digit'})),el('td','',String(point.count)));
    const source=el('td','',point.source==='capture'?'Saved capture':'Monitor event');
    if(point.run_id&&currentRuns.some(run=>run.folder===point.run_id)){
      const button=el('button','text-button','Inspect capture ↗');button.onclick=()=>openObservationCapture(point);source.append(button);
    }
    row.append(source);body.append(row);
  }
}
function graphPhotoObservations(points) {
  const slots=new Map();
  const clock=new Intl.DateTimeFormat('en-US',{timeZone:occupancyData?.timezone||'America/Los_Angeles',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
  for(const point of points){
    if(point.source!=='capture'||!point.run_id)continue;
    const stamp=new Date(point.time);
    if(!Number.isFinite(stamp.getTime()))continue;
    const parts=Object.fromEntries(clock.formatToParts(stamp).map(part=>[part.type,part.value]));
    const minute=Number(parts.hour)*60+Number(parts.minute);
    if(minute<480||minute>940||minute%10!==0)continue;
    const existing=slots.get(minute);
    // Use the earliest photo in the scheduled minute; prefer the original run on ties.
    if(!existing||stamp<new Date(existing.time)||(stamp.getTime()===new Date(existing.time).getTime()&&point.run_id<existing.run_id)){
      slots.set(minute,{...point,graphHour:minute/60});
    }
  }
  return [...slots.values()].sort((a,b)=>a.graphHour-b.graphHour);
}
function renderOccupancy() {
  const svg=$('occupancy-chart'), points=occupancyData?.observations||[];
  const school=graphTimeRange==='school',startHour=school?8:0,endHour=school?15+40/60:24;
  const visiblePoints=graphPhotoObservations(points);
  const rangeLabel=school?'08:00–15:40':'00:00–24:00';
  svg.replaceChildren(svgNode('title',{id:'occupancy-svg-title'},'Observed people across the selected day, bar graph'),svgNode('desc',{id:'occupancy-svg-description'},`Horizontal axis: ${school?'8 AM to 3:40 PM':'midnight to midnight'} in the room timezone. Vertical axis: number of people. Each bar represents one photo taken during a ten-minute clock mark from 8 AM through 3:40 PM. Only one photo per clock mark is shown; monitor events and off-schedule photos are excluded. Baseline marks indicate zero people. Blank periods have no saved observations. Focus a bar to read its count and time. Activate it to open its matching photo.`));
  const left=62,right=972,top=28,bottom=244,step=Math.max(1,Math.ceil(Math.max(5,...visiblePoints.map(p=>p.count))/4)),ceiling=step*4;
  const x=point=>left+((point.graphHour-startHour)/(endHour-startHour))*(right-left), y=count=>bottom-(count/ceiling)*(bottom-top);
  for(let i=0;i<=4;i++){
    const count=i*step,py=y(count);
    svg.append(svgNode('line',{x1:left,x2:right,y1:py,y2:py,class:'chart-grid'}),svgNode('text',{x:left-14,y:py+4,'text-anchor':'end',class:'chart-axis'},count));
  }
  const ticks=school?[8,9,10,11,12,13,14,15,endHour]:[0,4,8,12,16,20,24];
  for(const hour of ticks){
    const px=left+((hour-startHour)/(endHour-startHour))*(right-left);
    const minute=Math.round(hour*60),label=`${String(Math.floor(minute/60)).padStart(2,'0')}:${String(minute%60).padStart(2,'0')}`;
    svg.append(svgNode('line',{x1:px,x2:px,y1:top,y2:bottom,class:'chart-grid vertical'}),svgNode('text',{x:px,y:bottom+28,'text-anchor':hour===startHour?'start':hour===endHour?'end':'middle',class:'chart-axis'},label));
  }
  svg.append(svgNode('text',{x:left,y:16,class:'chart-axis'},'PEOPLE'));
  const pixelsPerHour=(right-left)/(endHour-startHour);
  const nominalWidth=Math.min(14,pixelsPerHour*8/60);
  for(const [index,point] of visiblePoints.entries()){
    const neighbors=[visiblePoints[index-1],visiblePoints[index+1]].filter(Boolean);
    const gaps=neighbors.map(other=>Math.abs(other.graphHour-point.graphHour)*pixelsPerHour).filter(gap=>gap>0);
    const width=Math.max(.5,Math.min(nominalWidth,...gaps.map(gap=>gap*.75)));
    const height=bottom-y(point.count),zero=point.count===0;
    const target=svgNode('g',{class:'occupancy-observation',tabindex:0,role:'button','data-observation-time':point.time,'aria-label':`${point.count} people at ${roomTime(point.time,{hour:'numeric',minute:'2-digit',second:'2-digit'})}; open photo`});
    target.append(svgNode('rect',{x:x(point)-width/2,y:zero?bottom-1:y(point.count),width,height:zero?2:height,class:zero?'occupancy-bar zero':'occupancy-bar'}));
    const hitWidth=Math.max(width,12),hitHeight=Math.max(height,16);
    target.append(svgNode('rect',{x:x(point)-hitWidth/2,y:bottom-hitHeight,width:hitWidth,height:hitHeight+2,class:'occupancy-hit-target'}));
    target.append(svgNode('title',{},`${point.count} people · ${roomTime(point.time)} · Open photo`));
    target.onfocus=target.onmouseenter=()=>showObservation(point);
    target.onclick=()=>openObservationCapture(point);
    target.onkeydown=event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();openObservationCapture(point);}};
    svg.append(target);
  }
  if(!visiblePoints.length)svg.append(svgNode('text',{x:(left+right)/2,y:(top+bottom)/2,'text-anchor':'middle',class:'chart-empty'},occupancyData?'No ten-minute photo observations for this day':'Loading saved observations…'));
  $('occupancy-peak').textContent=occupancyData?.peak??'—';
  $('occupancy-total').textContent=occupancyData?`${points.length} saved ${points.length===1?'observation':'observations'} on selected day`:'No daily observations loaded';
  $('occupancy-zone').textContent=occupancyData?occupancyData.timezone.replaceAll('_',' '):'Camera local time';
  $('occupancy-day-label').textContent=selectedDay?new Date(selectedDay+'T12:00:00Z').toLocaleDateString(undefined,{timeZone:'UTC',weekday:'long',month:'long',day:'numeric',year:'numeric'})+` · ${rangeLabel}`:'Loading the daily graph…';
  $('graph-school-hours').setAttribute('aria-pressed',String(school));
  $('graph-full-day').setAttribute('aria-pressed',String(!school));
  $('graph-range-note').textContent=school?'10-minute photos · 8 AM–3:40 PM':'Full-day axis · 10-minute photos only';
  $('graph-mobile-hint').textContent=school?'Swipe across the graph to see 8 AM–3:40 PM.':'Swipe across the graph to see all 24 hours.';
  $('next-day').disabled=!selectedDay||!roomToday||selectedDay>=roomToday;
  $('previous-day').disabled=!selectedDay;
  if(roomToday)$('occupancy-date').max=roomToday;
  if(selectedDay)$('occupancy-date').value=selectedDay;
  $('captures-date').value=selectedDay||'';
  if(roomToday)$('captures-date').max=roomToday;
  $('captures-previous-day').disabled=!selectedDay;
  $('captures-next-day').disabled=!selectedDay||!roomToday||selectedDay>=roomToday;
  $('capture-day-label').textContent=selectedDay?new Date(selectedDay+'T12:00:00Z').toLocaleDateString(undefined,{timeZone:'UTC',month:'long',day:'numeric',year:'numeric'})+' · Pacific time':'Choose a day';
  const selected=visiblePoints.find(point=>point.time===selectedObservationTime)||visiblePoints.at(-1);
  if(selected)showObservation(selected);else $('occupancy-readout').textContent='No qualifying photos were recorded from 8 AM to 3:40 PM. Blank slots do not mean zero people.';
  const latest=occupancyData?.latest_observation;
  $('people-observed-at').textContent=latest?'Observed '+roomTime(latest.time,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})+(Date.now()-new Date(latest.time)>900000?' · not current':''):'No timestamped people observation';
  $('people-observed-at').classList.toggle('stale',!!latest&&Date.now()-new Date(latest.time)>900000);
  renderObservationTable(visiblePoints);
}
async function fetchOccupancy() {
  const request=++occupancyRequest,requestedDay=selectedDay;
  try{
    const response=await fetch('/api/occupancy'+(requestedDay?'?day='+encodeURIComponent(requestedDay):''),{cache:'no-store',signal:AbortSignal.timeout(8000)});
    if(!response.ok)throw Error('Daily observations unavailable');
    const data=await response.json();
    if(request!==occupancyRequest)return;
    if(!Array.isArray(data.observations)||!/^\d{4}-\d{2}-\d{2}$/.test(data.day))throw Error('Invalid occupancy response');
    if(followToday&&requestedDay&&requestedDay!==data.today){selectedDay=data.today;return fetchOccupancy();}
    selectedDay=data.day;roomToday=data.today;
    const signature=JSON.stringify(data);
    occupancyData=data;
    if(signature!==occupancySignature){occupancySignature=signature;renderOccupancy();}
    const warnings=Array.isArray(data.warnings)?data.warnings:[];
    $('occupancy-warning').hidden=!warnings.length;$('occupancy-warning').textContent=warnings.join(' ');
    if(data.preview)$('demo-notice').hidden=false;
  }catch{
    if(request!==occupancyRequest)return;
    if(occupancyData?.day!==selectedDay){occupancyData=null;occupancySignature='';renderOccupancy();}
    $('occupancy-warning').hidden=false;$('occupancy-warning').textContent='People-count observations are unavailable. Retrying automatically; any displayed counts are previously saved data.';
  }
}
function changeObservationDay(day) {
  if(!/^\d{4}-\d{2}-\d{2}$/.test(day)||day>roomToday)return;
  clearGapPair();selectedDay=day;followToday=day===roomToday;selectedObservationTime=null;observationCaptureRequest++;occupancyData=null;occupancySignature='';captureRequest++;currentRuns=[];selectedFolder=null;capturesConnected=false;failedImage=null;renderDisplay();renderGallery();renderOccupancy();refresh();
}
function offsetObservationDay(offset){if(!selectedDay)return;const value=new Date(selectedDay+'T12:00:00Z');value.setUTCDate(value.getUTCDate()+offset);changeObservationDay(value.toISOString().slice(0,10));}
$('occupancy-date').onchange=event=>changeObservationDay(event.target.value);
$('captures-date').onchange=event=>changeObservationDay(event.target.value);
$('captures-previous-day').onclick=()=>offsetObservationDay(-1);$('captures-next-day').onclick=()=>offsetObservationDay(1);
$('captures-today').onclick=()=>{if(roomToday)changeObservationDay(roomToday);};
$('previous-day').onclick=()=>offsetObservationDay(-1);$('next-day').onclick=()=>offsetObservationDay(1);
$('today-btn').onclick=()=>{if(roomToday)changeObservationDay(roomToday);};
for(const [id,range] of [['graph-school-hours','school'],['graph-full-day','day']]){
  $(id).onclick=()=>{if(graphTimeRange!==range){graphTimeRange=range;renderOccupancy();}};
}
$('observations-toggle').onclick=()=>{const show=$('observations-table').hidden;$('observations-table').hidden=!show;$('observations-toggle').setAttribute('aria-expanded',String(show));$('observations-toggle').textContent=show?'Hide observations':'Show observations';};

function updateFreshness() {
  const latest=occupancyData?.latest_observation;
  if(latest){const staleCount=Date.now()-new Date(latest.time)>900000;$('people-observed-at').textContent='Observed '+roomTime(latest.time,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})+(staleCount?' · not current':'');$('people-observed-at').classList.toggle('stale',staleCount);}
  const date=captureDate(currentRuns[0]), age=date?Math.max(0,Date.now()-date.getTime()):null;
  const stale=age!==null&&age>120000;
  $('status-badge').textContent=monitorConnected&&capturesConnected?'Archive connected':monitorConnected||capturesConnected?'Partial connection':'Disconnected · retrying';
  $('status-dot').classList.toggle('online',monitorConnected&&capturesConnected);
  $('monitor-sync').textContent=lastMonitorCheck?`${monitorConnected?'Inventory checked':'Last successful inventory check'} at ${lastMonitorCheck.toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit',second:'2-digit'})}`:'Waiting for monitoring data';
  $('freshness').classList.toggle('stale',stale||!capturesConnected);
  $('freshness').textContent=!capturesConnected?'Capture archive unavailable · retrying':!date?'No saved captures yet':`Latest capture: ${captureText(currentRuns[0])}${stale?' · no recent capture':''}`;
}
async function fetchRuns() {
  const request=++captureRequest,requestedDay=selectedDay;
  if(!requestedDay)return;
  try{
    const response=await fetch('/api/latest?day='+encodeURIComponent(requestedDay),{cache:'no-store',signal:AbortSignal.timeout(8000)});
    if(!response.ok)throw Error('Capture archive unavailable');
    const data=await response.json();if(request!==captureRequest||requestedDay!==selectedDay)return;if(!Array.isArray(data.runs)||data.day!==requestedDay)throw Error('Invalid capture response');
    const runs=data.runs.filter(r=>r&&typeof r.folder==='string').map(normalizeRun).filter(r=>r.original||r.overlay);
    const changed=JSON.stringify(runs)!==JSON.stringify(currentRuns)||!capturesConnected;
    currentRuns=runs;capturesConnected=true;
    const list=visibleRuns();
    if(followLatest||!list.some(r=>r.folder===selectedFolder)){const previous=selectedFolder;selectedFolder=list[0]?.folder||null;if(previous!==selectedFolder)clearGapPair();failedImage=null;}
    renderDisplay();if(changed){renderGallery();if(occupancyData)renderObservationTable();}
    if(data.preview)$('demo-notice').hidden=false;
  }catch{if(request!==captureRequest||requestedDay!==selectedDay)return;capturesConnected=false;if(!currentRuns.length)renderGallery();}
  updateFreshness();
}
async function fetchMonitor() {
  if(monitorLoading)return;
  monitorLoading=true;
  try{
    const response=await fetch('/api/object-monitor?limit=1',{cache:'no-store',signal:AbortSignal.timeout(8000)});
    if(!response.ok)throw Error('Object monitor unavailable');
    const data=await response.json();monitorStateAvailable=!!data.state_available;
    const objects=Object.values(data.objects||{}).filter(o=>o&&typeof o==='object');
    $('objects-present').textContent=monitorStateAvailable?objects.filter(o=>o.status==='present').length:'—';
    $('objects-missing').textContent='N/A';
    $('people-count').textContent=monitorStateAvailable&&Number.isFinite(data.person_count)?data.person_count:'—';
    monitorConnected=true;lastMonitorCheck=new Date();
    const notes=Array.isArray(data.warnings)?data.warnings:[];
    $('monitor-notice').hidden=notes.length===0&&monitorStateAvailable;
    $('monitor-notice').textContent=notes.join(' ')||'No saved object inventory yet. Counts remain unavailable until the monitor records an observation.';
  }catch{
    monitorConnected=false;$('monitor-notice').hidden=false;
    $('monitor-notice').textContent='Monitoring connection lost. Showing the last loaded inventory; retrying automatically.';
  }finally{monitorLoading=false;updateFreshness();}
}

function captureStatusTime(stamp, zone, includeDay=false) {
  if(!stamp)return '—';
  const date=new Date(stamp);if(isNaN(date))return '—';
  return date.toLocaleString(undefined,{timeZone:zone,hour:'numeric',minute:'2-digit',...(includeDay?{month:'short',day:'numeric'}:{})});
}
async function fetchCaptureStatus() {
  const panel=$('capture-status-state');
  try{
    const response=await fetch('/api/capture-status',{cache:'no-store',signal:AbortSignal.timeout(8000)});
    if(!response.ok)throw Error('Capture status unavailable');
    const data=await response.json();
    const labels={waiting:'On schedule',capturing:'Taking picture',processing:'Processing',problem:'Needs attention',outside_hours:'Outside capture hours',paused:'Paused',unavailable:'Status unavailable'};
    if(!labels[data.state])throw Error('Invalid capture status');
    const zone=data.timezone||'America/Los_Angeles';
    panel.textContent=labels[data.state];panel.dataset.state=data.state;
    $('capture-status-message').textContent=data.message;
    $('capture-status-last').textContent=data.state==='unavailable'?'—':data.last_capture?captureStatusTime(data.last_capture,zone,true):'No saved picture';
    const analysis=data.analysis==='complete'?`Complete · ${data.people_count} ${data.people_count===1?'person':'people'} detected`:data.analysis==='processing'?'Waiting for analysis':data.analysis==='delayed'?'Analysis delayed':'No analysis yet';
    $('capture-status-analysis').textContent=data.state==='unavailable'?'—':analysis;
    $('capture-status-next').textContent=data.next_capture?captureStatusTime(data.next_capture,zone,true):data.state==='paused'?'Schedule paused':'Unavailable';
    const progress=Number.isInteger(data.planned_today);
    $('capture-status-progress').textContent=progress?`${data.captured_today} / ${data.planned_today} taken`:'—';
    $('capture-status-meter').hidden=!progress||data.planned_today===0;if(progress){$('capture-status-meter').max=data.planned_today;$('capture-status-meter').value=data.captured_today;}
    $('capture-status-processed').textContent=progress?`${data.processed_today} analyzed${data.missed_today?` · ${data.missed_today} missed`:''}${data.other_pictures_today?` · ${data.other_pictures_today} other photos`:''}`:'';
  }catch{
    panel.textContent='Status unavailable';panel.dataset.state='unavailable';
    $('capture-status-message').textContent='Capture status could not be checked. Retrying automatically.';
    for(const id of ['last','analysis','next','progress'])$('capture-status-'+id).textContent='—';
    $('capture-status-processed').textContent='';$('capture-status-meter').hidden=true;
  }
}

async function refresh(){const button=$('refresh-btn');button.disabled=true;try{await Promise.all([fetchMonitor(),fetchMaskCategories(),fetchOccupancy(),fetchCaptureStatus(),fetchObjectRules()]);await fetchRuns();}finally{button.disabled=false;}}
async function poll(){if(!document.hidden)await refresh();setTimeout(poll,5000);}
$('refresh-btn').onclick=refresh;
$('original-btn').onclick=()=>setView('original');$('overlay-btn').onclick=()=>setView('overlay');
$('changes-filter').onchange=event=>{changesOnly=event.target.checked;const list=visibleRuns(),previous=selectedFolder;if(!list.some(r=>r.folder===selectedFolder))selectedFolder=list[0]?.folder||null;if(previous!==selectedFolder)clearGapPair();renderDisplay();renderGallery();};
$('latest-btn').onclick=()=>{followLatest=true;const previous=selectedFolder;selectedFolder=visibleRuns()[0]?.folder||null;if(previous!==selectedFolder)clearGapPair();failedImage=null;renderDisplay();renderGallery();};
function navigate(step){const list=visibleRuns(),i=list.findIndex(r=>r.folder===selectedFolder),next=list[i+step];if(next)selectCapture(next.folder);}
$('prev-btn').onclick=()=>navigate(-1);$('next-btn').onclick=()=>navigate(1);
$('featured-image').onerror=()=>{failedImage=imageForRun(selectedRun());renderDisplay();};
$('expand-btn').onclick=()=>{const run=selectedRun(),url=displayImageUrl(run);if(!url)return;$('expanded-image').src=url;$('dialog-caption').textContent=captureText(run);$('dialog-title').textContent=selectedObject()?'Selected object':viewMode==='original'?'Original capture':'Detection overlay';$('image-dialog').showModal();};
$('masks-all').onclick=()=>{for(const category of maskCategories())excludedMaskCategories.delete(category);saveMaskSelection();};
$('masks-none').onclick=()=>{for(const category of maskCategories())excludedMaskCategories.add(category);saveMaskSelection();};
$('close-dialog').onclick=()=>$('image-dialog').close();
$('image-dialog').onclick=event=>{if(event.target===$('image-dialog')){const r=event.target.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)event.target.close();}};
function updateDashboardNav() {
  const section=location.hash||'#occupancy';
  for(const link of document.querySelectorAll('.topbar nav a')){
    const active=link.hash===section;link.classList.toggle('nav-active',active);
    if(active)link.setAttribute('aria-current','location');else link.removeAttribute('aria-current');
  }
}
window.addEventListener('hashchange',updateDashboardNav);updateDashboardNav();
$('clear-object').onclick=()=>{selectedObjectId=null;inspectionError='';overlapIds=[];hitTicket++;failedImage=null;renderDisplay();};
$('gap-clear').onclick=()=>{clearGapPair();renderDepthChecker();};
$('gap-measure').onclick=measureGap;
$('depth-checker-image').onclick=selectDepthObjectAt;
$('featured-image').onclick=async event=>{
  const run=selectedRun(),data=inspectionData;
  if(!run||data?.run_id!==run.folder||!visibleDetections().length)return;
  const box=event.currentTarget.getBoundingClientRect(),scale=Math.min(box.width/data.width,box.height/data.height);
  const x=Math.floor((event.clientX-box.left-(box.width-data.width*scale)/2)/scale);
  const y=Math.floor((event.clientY-box.top-(box.height-data.height*scale)/2)/scale);
  if(x<0||y<0||x>=data.width||y>=data.height)return;
  const query=new URLSearchParams({x:String(x),y:String(y)});
  const categories=[...new Set(visibleDetections().map(item=>item.category))];
  for(const category of categories)query.append('categories',category);
  const ticket=++hitTicket;inspectionError='Finding the mask at this point…';renderInspector();
  try{
    const response=await fetch(`/api/detections/${encodeURIComponent(run.folder)}/hit?${query}`,{cache:'no-store',signal:AbortSignal.timeout(8000)});
    if(!response.ok)throw Error('This saved mask could not be inspected.');
    const hit=await response.json();
    if(ticket!==hitTicket||run.folder!==selectedRun()?.folder)return;
    overlapIds=Array.isArray(hit.hit_ids)?hit.hit_ids:[];
    if(hit.selected_id!==null&&visibleDetections().some(item=>item.id===hit.selected_id))chooseObject(hit.selected_id);
    else{selectedObjectId=null;inspectionError='No selected-category mask at this point. Try another object or choose from the list.';renderDisplay();}
  }catch(error){if(ticket===hitTicket){inspectionError=error.message;renderInspector();}}
};
$('featured-image').onerror=()=>{
  if(selectedObjectId!==null){selectedObjectId=null;inspectionError='The selected mask could not be highlighted. Showing the capture view.';renderDisplay();}
  else{failedImage=$('featured-image').getAttribute('src');renderDisplay();}
};

// Live video is opt-in, video-only, and stays in memory until the view is stopped.
let liveController=null,liveImageUrl=null,liveSession=0,liveWatchdog=null,liveLastFrame=0;
function stopLiveView(message='Start live view to see the room now.',state='stopped') {
  liveSession++;
  liveController?.abort();liveController=null;
  clearInterval(liveWatchdog);liveWatchdog=null;
  const image=$('live-image');image.onload=null;image.onerror=null;
  image.removeAttribute('src');image.hidden=true;
  if(liveImageUrl)URL.revokeObjectURL(liveImageUrl);liveImageUrl=null;
  $('live-empty').hidden=false;$('live-message').textContent=message;
  $('live-status').textContent=state==='error'?'Unavailable':'Stopped';
  $('live-status').dataset.state=state;
  $('live-start').disabled=false;$('live-stop').disabled=true;
}
function liveMarker(bytes,second,from=0) {
  for(let i=from;i<bytes.length-1;i++)if(bytes[i]===255&&bytes[i+1]===second)return i;
  return -1;
}
async function startLiveView() {
  if(liveController||document.hidden)return;
  const session=++liveSession,controller=new AbortController();liveController=controller;
  const started=Date.now();liveLastFrame=0;
  $('live-start').disabled=true;$('live-stop').disabled=false;
  $('live-status').textContent='Connecting';$('live-status').dataset.state='connecting';
  $('live-message').textContent='Connecting to the camera…';
  const image=$('live-image');
  image.onload=()=>{
    if(session!==liveSession)return;
    liveLastFrame=Date.now();image.hidden=false;$('live-empty').hidden=true;
    if($('live-status').dataset.state!=='live'){
      $('live-status').textContent='Live video';$('live-status').dataset.state='live';
    }
  };
  image.onerror=()=>{if(session===liveSession)stopLiveView('The video could not be displayed. Start again to retry.','error');};
  liveWatchdog=setInterval(()=>{
    if(session!==liveSession)return;
    if((liveLastFrame&&Date.now()-liveLastFrame>6000)||(!liveLastFrame&&Date.now()-started>12000)){
      stopLiveView('The camera stopped sending video. Start again to reconnect.','error');
    }
  },1000);
  let reader;
  try{
    const response=await fetch('/api/live/stream.mjpg',{cache:'no-store',signal:controller.signal});
    if(!response.ok||!response.body)throw Error('The camera feed is unavailable. Try again later.');
    if(!response.headers.get('content-type')?.includes('multipart/x-mixed-replace'))throw Error('Live viewing is unavailable. Refresh the page and try again.');
    reader=response.body.getReader();let buffer=new Uint8Array(0);
    while(session===liveSession){
      const {value,done}=await reader.read();if(done)break;
      const joined=new Uint8Array(buffer.length+value.length);joined.set(buffer);joined.set(value,buffer.length);buffer=joined;
      while(session===liveSession){
        const start=liveMarker(buffer,216);
        if(start<0){buffer=buffer.slice(-1);break;}
        if(start)buffer=buffer.slice(start);
        const end=liveMarker(buffer,217,2);
        if(end<0)break;
        const jpeg=buffer.slice(0,end+2);buffer=buffer.slice(end+2);
        if(liveImageUrl)URL.revokeObjectURL(liveImageUrl);
        liveImageUrl=URL.createObjectURL(new Blob([jpeg],{type:'image/jpeg'}));
        image.src=liveImageUrl;
      }
      if(buffer.length>12*1024*1024)throw Error('The video could not be displayed. Start again to retry.');
    }
    if(session===liveSession)stopLiveView('The live connection ended. Start again to reconnect.','error');
  }catch(error){
    if(session===liveSession&&!controller.signal.aborted)stopLiveView(error.message||'The live connection was lost. Start again to reconnect.','error');
  }finally{
    if(reader){try{await reader.cancel();}catch{}reader.releaseLock();}
  }
}
const livePanel=$('live-view'),liveFullscreen=$('live-fullscreen');
function setLiveExpanded(expanded) {
  livePanel.classList.toggle('live-expanded',expanded);
  document.body.classList.toggle('live-fullscreen-open',expanded);
  liveFullscreen.textContent=expanded?'Exit fullscreen':'Fullscreen';
  liveFullscreen.setAttribute('aria-pressed',String(expanded));
}
async function exitLiveFullscreen() {
  if(document.fullscreenElement===livePanel){try{await document.exitFullscreen();}catch{}}
  if(document.fullscreenElement===livePanel)return;
  setLiveExpanded(false);liveFullscreen.focus({preventScroll:true});
}
liveFullscreen.onclick=async()=>{
  if(livePanel.classList.contains('live-expanded')){await exitLiveFullscreen();return;}
  setLiveExpanded(true);
  if(livePanel.requestFullscreen){try{await livePanel.requestFullscreen();}catch{/* Keep the browser-window fallback. */}}
};
document.addEventListener('fullscreenchange',()=>{
  if(document.fullscreenElement!==livePanel&&livePanel.classList.contains('live-expanded')){
    setLiveExpanded(false);liveFullscreen.focus({preventScroll:true});
  }
});
document.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&livePanel.classList.contains('live-expanded')){
    event.preventDefault();exitLiveFullscreen();
  }
});

$('live-start').onclick=startLiveView;
$('live-stop').onclick=()=>stopLiveView('Live view stopped. Start it again whenever you need it.');
document.addEventListener('visibilitychange',()=>{if(document.hidden&&liveController)stopLiveView('Live view stopped while this tab was hidden.');});
window.addEventListener('pagehide',()=>stopLiveView());


// The server gates every dashboard API on finished training. If this browser's
// training record is reset or lost, return to training instead of showing blanks.
async function checkTraining(){try{const response=await fetch('/api/onboarding/status',{cache:'no-store'});if(response.status===403){location.assign('/onboarding');return;}if(!response.ok)return;const status=await response.json();if(!status.unlocked)location.assign('/onboarding');}catch{}}
setInterval(checkTraining,60000);

renderDisplay();renderGallery();renderOccupancy();poll();setInterval(updateFreshness,30000);
