// Keep a broken asset or startup exception from looking like a dead login form.
const form=document.getElementById('loginForm');
const button=form.querySelector('button[type=submit]');
const message=document.getElementById('loginMessage');
form.onsubmit=event=>event.preventDefault();
try{
 await import('/cloud.js');
 if(message.textContent==='Loading Studio…')message.textContent='';
 button.disabled=false;
}catch(error){
 console.error('Studio startup failed',error);
 message.textContent='Studio could not start. Reload this page to retry. '+(error.message||'');
 button.disabled=true;
}
