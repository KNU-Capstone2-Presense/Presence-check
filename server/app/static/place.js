const registration=document.createElement('details');
registration.innerHTML=`<summary>기준 이미지 등록</summary><div id="ref-drop" class="ref-drop"><div id="ref-list" class="ref-grid"></div><input id="ref-file" type="file" accept="image/*" multiple hidden><button id="add-photo" class="ref-add">＋ 사진 추가</button><p class="ref-drop-hint">사진을 여기에 끌어다 놓으세요</p></div><div class="ref-fields"><div><label for="min-inliers">최소 Inlier 수</label><input id="min-inliers" type="number" min="4" max="5000" value="20" required></div><div><label for="min-ratio">최소 Inlier 비율</label><input id="min-ratio" type="number" min="0.01" max="1" step="0.01" value="0.4" required></div></div><button id="save-thresholds" class="ref-save">기준 적용</button><p id="ref-status" class="hint" role="status"></p>`;
const refStyle=document.createElement('style');
refStyle.textContent=`.ref-drop{border:1px solid transparent;border-radius:10px;padding:4px;transition:background .15s,border-color .15s}.ref-drop.drag-over{background:#edf7f4;border-color:#176c64}.ref-drop-hint{text-align:center;font-size:12px;color:#657c77;margin:8px 0}.ref-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-top:14px}.ref-grid:empty{display:none}.ref-tile{position:relative;aspect-ratio:1}.ref-tile img{width:100%;height:100%;object-fit:cover;border-radius:8px}.ref-tile button{position:absolute;right:3px;top:3px;width:24px;height:24px;padding:0;border-radius:50%;background:#fff;color:#344e47;box-shadow:0 1px 5px #0003;font-size:18px}.ref-add{width:100%;margin-top:12px;min-height:42px;background:white;color:#176c64;border:1px dashed #bbd1cd;font-size:13px}.ref-fields{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:6px}.ref-fields input{min-width:0}.ref-fields label{font-size:12px}.ref-save{width:100%;min-height:42px;margin-top:16px;font-size:13px}`;
document.head.append(refStyle);document.querySelector('.layout section').append(registration);
let refBusy=false;
function refLock(busy){refBusy=busy;registration.querySelectorAll('button,input').forEach(e=>e.disabled=busy)}
$('add-photo').onclick=()=>$('ref-file').click();
$('ref-file').onchange=()=>addReferenceFiles([...$('ref-file').files]);
async function addReferenceFiles(files){
 if(refBusy||!files.length)return;
 const place=$('place').value.trim();
 const min_inliers=Number($('min-inliers').value),min_ratio=Number($('min-ratio').value);
 const validThresholds=$('min-inliers').checkValidity()&&$('min-ratio').checkValidity();
 refLock(true);
 try{
  if(!place)throw Error('장소를 먼저 선택하세요');
  if(!validThresholds)throw Error('Inlier 수는 4~5000의 정수, 비율은 0.01~1 사이로 입력하세요');
  $('ref-status').textContent=`사진 ${files.length}장 추가 중…`;
  const all=await api('/api/places'),current=all.find(p=>p.place_id===place),count=current?.references?.length??(current?.reference_id?1:0);
  if(count+files.length>10)throw Error('사진은 최대 10장까지 등록할 수 있습니다');
  if(files.some(file=>!file.type.startsWith('image/')&&!(file.type===''&&/\.(jpe?g|png|webp|gif|bmp|avif|heic|heif)$/i.test(file.name))))throw Error('이미지 파일만 추가할 수 있습니다');
  for(let i=0;i<files.length;i++){
   const file=files[i];if(file.size>20*1024*1024)throw Error('사진은 각각 20MB 이하여야 합니다');
   const image=await createImageBitmap(file),scale=Math.min(1,1600/Math.max(image.width,image.height)),canvas=document.createElement('canvas');
   canvas.width=Math.round(image.width*scale);canvas.height=Math.round(image.height*scale);canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);image.close();
   await api('/api/places',{place_id:place,mode:'append',label:file.name.slice(0,80),image:{mime_type:'image/jpeg',data_base64:canvas.toDataURL('image/jpeg',.9).split(',')[1]},min_inliers,min_ratio});
   if($('place').value===place)$('ref-status').textContent=`${i+1}/${files.length}장 추가 완료`;
  }
 }catch(e){if($('place').value===place)$('ref-status').textContent=e.message}
 finally{$('ref-file').value='';try{await refreshReferences()}finally{refLock(false)}}
};
const refDrop=$('ref-drop');
let refDragDepth=0;
const isFileDrag=e=>Array.from(e.dataTransfer?.types||[]).includes('Files');
refDrop.addEventListener('dragenter',e=>{if(!isFileDrag(e))return;e.preventDefault();refDragDepth++;if(!refBusy)refDrop.classList.add('drag-over')});
refDrop.addEventListener('dragover',e=>{if(!isFileDrag(e))return;e.preventDefault();e.dataTransfer.dropEffect=refBusy?'none':'copy'});
refDrop.addEventListener('dragleave',()=>{refDragDepth=Math.max(0,refDragDepth-1);if(!refDragDepth)refDrop.classList.remove('drag-over')});
refDrop.addEventListener('drop',e=>{e.preventDefault();refDragDepth=0;refDrop.classList.remove('drag-over');const files=Array.from(e.dataTransfer?.files||[]);if(files.length)addReferenceFiles(files);else $('ref-status').textContent='파일 탐색기의 이미지 파일을 끌어다 놓으세요'});
// Prevent dropped files from replacing the administrator page.
window.addEventListener('dragover',e=>{if(isFileDrag(e))e.preventDefault()});
window.addEventListener('drop',e=>{if(isFileDrag(e))e.preventDefault();refDragDepth=0;refDrop.classList.remove('drag-over')});
$('save-thresholds').onclick=async()=>{
 const place=$('place').value.trim();
 if(!$('min-inliers').reportValidity()||!$('min-ratio').reportValidity())return;
 const payload={place_id:place,min_inliers:Number($('min-inliers').value),min_ratio:Number($('min-ratio').value)};
 refLock(true);try{await api('/api/places/thresholds',payload);if($('place').value===place)$('ref-status').textContent='기준 적용 완료'}catch(e){if($('place').value===place)$('ref-status').textContent=e.message}finally{refLock(false)}
};
const placeDialog=document.createElement('dialog');
placeDialog.innerHTML=`<div class="dialog-head"><h2>장소 검증 상세</h2><button id="close-place">닫기</button></div><strong id="place-result"></strong><p id="selected-reference" class="hint"></p><div class="image-pair"><div><p>기준 이미지</p><img id="reference-original" alt="기준 이미지"><p id="no-reference" hidden>기준 이미지 없음</p></div><div><p>인증 이미지</p><img id="query-original" alt="인증 이미지"></div></div><div id="place-boundary" class="metrics"></div><p id="place-reason" class="hint"></p><details open><summary>특징점 연결 보기</summary><img id="match-view" style="width:100%" alt="특징점 매칭"><p class="hint">초록 Inlier · 빨강 Outlier · 동일 높이 표시 · 최대 100개 연결선</p></details>`;
document.body.append(placeDialog);let placeStamp='';
$('close-place').onclick=()=>placeDialog.close();
function openPlaceDetail(a){placeStamp='';if(!placeDialog.open)placeDialog.showModal();updatePlaceDetail(a)}
function updatePlaceDetail(a){
 if(!placeDialog.open)return;const stamp=JSON.stringify(a);if(stamp===placeStamp)return;placeStamp=stamp;
 const p=a.result?.place;$('place-result').textContent=p?.decision||'판정 대기';
 $('query-original').src='/api/attempts/'+a.attempt_id+'/image';
 $('reference-original').hidden=!p?.reference_id;$('no-reference').hidden=!!p?.reference_id;
 if(p?.reference_id)$('reference-original').src='/api/references/'+p.reference_id;
 $('selected-reference').textContent=p?`기준 ${p.reference_count||1}장 비교 · 선택: ${p.reference_label||'기준 이미지'}`:'';
 const t=p?.thresholds;
 $('place-boundary').textContent=t?`Inlier ${p.inlier_count??'—'}개 / 기준 ≥ ${t.min_inliers}개 · 비율 ${p.inlier_ratio==null?'—':(p.inlier_ratio*100).toFixed(1)+'%'} / 기준 ≥ ${(t.min_ratio*100).toFixed(1)}%`:'판정 기준 없음';
 $('place-reason').textContent=p?.status==='inconclusive'?(p.reason||'판정에 필요한 정보 부족'):t?'':a.result?.message||'';
 $('match-view').parentElement.hidden=!p?.match_image_url;if(p?.match_image_url)$('match-view').src=p.match_image_url;
}

async function refreshReferences(){
 const place=$('place').value.trim();
 try{
  const all=await api('/api/places');if(place!==$('place').value.trim())return;
  const p=all.find(p=>p.place_id===place);
  $('min-inliers').value=p?.thresholds?.min_inliers??20;$('min-ratio').value=p?.thresholds?.min_ratio??.4;
  const refs=p?.references??(p?.reference_id?[{reference_id:p.reference_id,label:'기준 사진'}]:[]);
  $('ref-list').replaceChildren();
  for(const ref of refs){
   const tile=document.createElement('div');tile.className='ref-tile';
   const img=document.createElement('img');img.src='/api/references/'+ref.reference_id;img.alt=ref.label;img.title=ref.label;
   const remove=document.createElement('button');remove.textContent='×';remove.setAttribute('aria-label',ref.label+' 제거');remove.disabled=refBusy;
   remove.onclick=async()=>{refLock(true);try{await api('/api/places/remove-reference',{place_id:place,reference_id:ref.reference_id});if($('place').value===place)$('ref-status').textContent='사진 제거 완료';await refreshReferences()}catch(e){if($('place').value===place)$('ref-status').textContent=e.message}finally{refLock(false)}};
   tile.append(img,remove);$('ref-list').append(tile);
  }
  $('add-photo').textContent=refs.length?`＋ 사진 추가 (${refs.length}/10)`:'＋ 사진 추가';
 }catch(e){if($('place').value===place)$('ref-status').textContent=e.message}
}
$('place').addEventListener('change',()=>{$('ref-status').textContent='';refreshReferences()});registration.addEventListener('toggle',()=>{if(registration.open)refreshReferences()});refreshReferences();
