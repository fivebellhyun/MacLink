"""The connector reports only whether a text field has keyboard focus."""
import asyncio, json, sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'connector'))
from maclink import text_focused, watch_text_focus

class FakeAX:
 kAXFocusedUIElementAttribute='AXFocusedUIElement';kAXRoleAttribute='AXRole'
 def __init__(self,role,trusted=True,settable=False,focused=True):
  self.role=role;self.trusted=trusted;self.settable=settable;self.focused=focused
 def AXIsProcessTrusted(self):return self.trusted
 def AXUIElementCreateSystemWide(self):return 'system'
 def AXUIElementSetMessagingTimeout(self,element,seconds):pass
 def AXUIElementCopyAttributeValue(self,element,attribute,_):
  if attribute==self.kAXFocusedUIElementAttribute:return (0,'element') if self.focused else (-25212,None)
  return (0,self.role)
 def AXUIElementIsAttributeSettable(self,element,attribute,_):return (0,self.settable)

class FakeChannel:
 readyState='open'
 def __init__(self):self.sent=[]
 def send(self,raw):self.sent.append(json.loads(raw))

class TextFocus(unittest.TestCase):
 def test_text_roles_and_editable_selection(self):
  for role in ('AXTextField','AXTextArea','AXComboBox','AXSearchField'):self.assertTrue(text_focused(FakeAX(role)))
  self.assertTrue(text_focused(FakeAX('AXGroup',settable=True)))
  self.assertFalse(text_focused(FakeAX('AXButton')))
  self.assertFalse(text_focused(FakeAX('AXWebArea',settable=True)))
  self.assertFalse(text_focused(FakeAX('AXTextField',trusted=False)))
  self.assertFalse(text_focused(FakeAX('AXTextField',focused=False)))
 def test_watch_sends_only_changes(self):
  states=iter([False,False,True,True,False]);channel=FakeChannel();ticks=[0]
  def alive():ticks[0]+=1;return ticks[0]<=10
  asyncio.run(watch_text_focus(channel,alive,lambda:True,lambda:next(states,False),interval=0))
  self.assertEqual(channel.sent,[{'type':'focus','editable':False},{'type':'focus','editable':True},{'type':'focus','editable':False}])
if __name__=='__main__':unittest.main()
