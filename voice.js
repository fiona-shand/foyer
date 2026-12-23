import { Conversation } from '@elevenlabs/client'
export async function connect(handlers) {
  const response = await fetch('/voice/session', {method:'POST'})
  if (!response.ok) throw Error('Voice service unavailable.')
  const {signedUrl} = await response.json()
  return Conversation.startSession({
    signedUrl, connectionType:'websocket',
    clientTools:{check_event:handlers.check},
    onMessage:({message,source})=>handlers.say(source==='user'?'You':'Margot',message),
    onModeChange:({mode})=>handlers.mode(mode),
    onDisconnect:handlers.close,
    onError:()=>handlers.say('System','Audio interrupted. End the call to continue by hand.')
  })
}
