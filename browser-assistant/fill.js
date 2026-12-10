// Only the reviewed controls on the exact employer page can receive values.
async function fillApprovedForm() {
  const packet = await chrome.runtime.sendMessage('fill-approved-application');
  if (packet.error) return packet.error;
  if (packet.url !== location.origin + location.pathname) return 'Application URL changed.';
  const {candidate, cover_letter: letter} = packet;
  const values = {
    'full name': candidate.name, 'email': candidate.email, 'phone': candidate.phone,
    'where do you live? (city, country)': candidate.location,
    'why you? (optional)': letter, 'why this role? (optional, max 1,500 characters)': letter,
    'available from': packet.start_date,
  };
  let filled = 0;
  const lever = ['jobs.lever.co', 'jobs.eu.lever.co'].includes(location.hostname);
  const forms = [...document.forms].filter(form => lever
    ? form.querySelector('input[name=email]') && form.querySelector('input[type=file][name=resume]')
    : form.querySelector('input[type=email]') && form.querySelector('textarea') && form.querySelectorAll('input[type=file]').length === 1);
  if (forms.length !== 1) return 'Review the form manually. Its layout has changed.';
  for (const field of forms[0].querySelectorAll('input, textarea')) {
    if (field.disabled || field.readOnly || field.value) continue;
    const label = Array.from(field.labels ?? []).map(item => item.textContent.trim()).join(' ')
      .replace(/\s+/g, ' ').replace(/\s*\*$/, '').trim().toLowerCase();
    if (field.type === 'file' && (lever ? field.name === 'resume' : /pdf/i.test(field.accept))) {
      const bytes = Uint8Array.from(atob(packet.resume), ch => ch.charCodeAt(0));
      const data = new DataTransfer();
      data.items.add(new File([bytes], 'Resume.pdf', {type: 'application/pdf'}));
      field.files = data.files;
    } else {
      if (!['text', 'email', 'tel', 'date', 'textarea'].includes(field.type) || !field.getClientRects().length) continue;
      const leverFields = {name: candidate.name, phone: candidate.phone, email: candidate.email, comments: letter};
      const value = lever ? (Object.hasOwn(leverFields, field.name) && leverFields[field.name])
        : (Object.hasOwn(values, label) && values[label]);
      if (!value || (field.maxLength >= 0 && value.length > field.maxLength)) continue;
      const prototype = field.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(prototype, 'value').set.call(field, value);
      if (field.value !== value) continue;
    }
    field.dispatchEvent(new Event('input', {bubbles: true}));
    field.dispatchEvent(new Event('change', {bubbles: true}));
    filled++;
  }
  return 'CareerPilot filled ' + filled + ' empty fields. Review any remaining questions before submitting.';
}

fillApprovedForm().catch(() => 'CareerPilot could not fill this form. Check your local dashboard and reload.').then(message => {
  const status = document.createElement('p');
  status.setAttribute('role', 'status');
  status.textContent = message;
  document.querySelector('form')?.prepend(status);
});
