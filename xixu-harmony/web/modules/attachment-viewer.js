  let activePhotoDialog = null;

  function closeAttachmentViewer() {
    if (!activePhotoDialog) return false;
    activePhotoDialog.close();
    return true;
  }

  function openAttachmentViewer(trigger) {
    if (activePhotoDialog) return;
    const thumbnails = Array.from(trigger.closest('.xixu-attachment-grid').querySelectorAll('.xixu-photo-open'));
    const dialog = document.createElement('dialog');
    dialog.className = 'xixu-photo-dialog';
    dialog.setAttribute('aria-label', '查看图片');
    const button = (action, label, glyph) => '<button type="button" data-photo="'+action+'" aria-label="'+label+'">'+icon(glyph)+'</button>';
    dialog.innerHTML = '<header><span class="xixu-photo-count"></span>'+button('close','关闭图片','x')+'</header>'+
      '<div class="xixu-photo-stage"><div class="xixu-photo-plane"><img draggable="false" alt=""></div></div>'+
      '<footer><strong aria-live="polite"></strong><div class="xixu-photo-tools">'+button('prev','上一张','chevron-left')+
      button('zoom','放大图片','zoom-in')+button('next','下一张','chevron-right')+'</div></footer>';
    const stage = dialog.querySelector('.xixu-photo-stage');
    const photo = stage.querySelector('img');
    const count = dialog.querySelector('.xixu-photo-count');
    const caption = dialog.querySelector('strong');
    const control = action => dialog.querySelector('[data-photo="'+action+'"]');
    let index = thumbnails.indexOf(trigger), enlarged = false, start = null;

    function setZoom(value) {
      enlarged = value;
      stage.classList.toggle('is-enlarged', value);
      control('zoom').setAttribute('aria-label', value ? '适应屏幕' : '放大图片');
      control('zoom').setAttribute('aria-pressed', String(value));
      if (value && photo.naturalHeight && photo.naturalWidth) {
        const fit = Math.min(stage.clientWidth, stage.clientHeight * photo.naturalWidth / photo.naturalHeight);
        photo.style.width = Math.max(stage.clientWidth, fit * 2) + 'px';
        stage.scrollLeft = (stage.scrollWidth - stage.clientWidth) / 2;
        stage.scrollTop = 0;
      } else {
        photo.style.width = '';
        stage.scrollTo(0, 0);
      }
    }

    function show(next, opening = false) {
      if (next < 0 || next >= thumbnails.length) return;
      const thumb = thumbnails[next].querySelector('img');
      const direction = Math.sign(next - index);
      index = next;
      setZoom(false);
      photo.src = thumb.currentSrc || thumb.src;
      photo.alt = thumb.alt;
      caption.textContent = thumb.alt;
      count.textContent = (index + 1) + ' / ' + thumbnails.length;
      for (const [action, edge] of [['prev', 0], ['next', thumbnails.length - 1]]) {
        control(action).hidden = thumbnails.length === 1;
        control(action).disabled = index === edge;
      }
      if (motionAllowed()) {
        photo.getAnimations().forEach(animation => animation.cancel());
        const rect = thumb.getBoundingClientRect(), frame = stage.getBoundingClientRect();
        const offset = opening ? 'translate('+ (rect.left + rect.width/2 - frame.left - frame.width/2) +'px,'+
          (rect.top + rect.height/2 - frame.top - frame.height/2) +'px) scale(.3)' : 'translateX('+direction*22+'px)';
        photo.animate([{transform:offset,opacity:.25},{transform:'none',opacity:1}],{duration:opening?230:150,easing:smoothEase});
      }
    }

    dialog.addEventListener('click', event => {
      const action = event.target.closest('[data-photo]')?.dataset.photo;
      if (action === 'close') closeAttachmentViewer();
      if (action === 'prev') show(index - 1);
      if (action === 'next') show(index + 1);
      if (action === 'zoom' && photo.naturalWidth) setZoom(!enlarged);
    });
    dialog.addEventListener('keydown', event => {
      if (enlarged || !['ArrowLeft','ArrowRight'].includes(event.key)) return;
      event.preventDefault();
      show(index + (event.key === 'ArrowRight' ? 1 : -1));
    });
    stage.addEventListener('pointerdown', event => {
      start = !enlarged && event.isPrimary && event.button === 0 ? {id:event.pointerId,x:event.clientX,y:event.clientY} : null;
      if (start) stage.setPointerCapture(event.pointerId);
    });
    stage.addEventListener('pointercancel', () => { start = null; });
    stage.addEventListener('pointerup', event => {
      if (!start || start.id !== event.pointerId) return;
      const dx = event.clientX - start.x, dy = event.clientY - start.y;
      start = null;
      if (Math.abs(dx) > 42 && Math.abs(dx) > Math.abs(dy)*1.3) show(index + (dx < 0 ? 1 : -1));
    });
    dialog.addEventListener('close', () => {
      activePhotoDialog = null;
      dialog.remove();
      if (trigger.isConnected) trigger.focus({preventScroll:true});
      syncBackState();
    }, {once:true});
    root.append(dialog);
    activePhotoDialog = dialog;
    dialog.showModal();
    show(index, true);
    icons();
    syncBackState();
  }

  root.addEventListener('click', event => {
    const trigger = event.target.closest('.xixu-photo-open');
    if (trigger) openAttachmentViewer(trigger);
  });
