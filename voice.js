import { Conversation } from '@elevenlabs/client'
export async function connect(handlers) {
  const response = await fetch('/voice/session', {method:'POST'})
  if (!response.ok) throw Error('Voice service unavailable.')
  const {signedUrl} = await response.json()
  return Conversation.startSession({
    signedUrl, connectionType:'websocket',
    // Common names for the same check, in case the agent's tool is not called check_event.
    clientTools:Object.fromEntries(['check_event','check_availability','checkAvailability','check_calendar','get_quote'].map(name=>[name,handlers.check])),
    onUnhandledClientToolCall:({tool_name})=>handlers.unknownTool(tool_name),
    onMessage:({message,source})=>handlers.say(source==='user'?'You':handlers.host,message),
    onModeChange:({mode})=>handlers.mode(mode),
    onDisconnect:handlers.close,
    onError:()=>handlers.say('System','Audio interrupted. End the call to continue by hand.')
  })
}
