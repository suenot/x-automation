"""An invented page with the parts of X's composer that posting.py uses, and the answers of its CreateTweet request."""

import json

ME = "1000"
HTML = """<!doctype html><meta charset="utf-8"><body>
<div data-testid="tweetTextarea_0" contenteditable="true">background composer</div>
<button data-testid="tweetButton" disabled>Background Post</button>
<div role="dialog"><div role="dialog" id="composer">
  <div data-testid="tweetTextarea_0" contenteditable="true" style="white-space:pre-wrap;width:500px;min-height:60px;border:1px solid"></div>
  <input data-testid="fileInput" type="file" multiple style="display:none">
  <div data-testid="attachments"></div>
  <button data-testid="tweetButton" disabled>Post</button>
</div></div>
<script>
const box = document.querySelector('#composer'), field = box.querySelector('[contenteditable]'), button = box.querySelector('button');
const files = box.querySelector('input'), attached = box.querySelector('[data-testid="attachments"]');
const limit = 280, refresh = () => { button.disabled = !(field.textContent.trim() || attached.children.length) || field.textContent.length > limit; };
if (location.search === '?draft') field.textContent = 'unfinished';
field.oninput = event => {
  refresh();
  if (event.data && event.data.length > 1) getSelection().collapse(getSelection().focusNode, 0);  // as X's editor does
};
let list = null;
field.onkeyup = event => {  // completions of a typed hashtag cover the button, as on X
  if (list || event.key === 'Escape' || !/(^|\\s)#\\w+$/.test(field.textContent)) return;
  list = document.createElement('div');
  list.role = 'listbox';
  list.style = 'position:fixed;inset:0';
  document.body.append(list);
};
field.onkeydown = event => {
  if (event.key !== 'Escape') return;
  if (list) { list.remove(); list = null; }
  else box.insertAdjacentHTML('beforeend', '<div role="dialog">Save post?</div>');
};
files.onchange = () => {
  for (const file of files.files) {
    if (file.name.includes('broken')) {
      const toast = document.createElement('div');
      toast.dataset.testid = 'toast';
      toast.textContent = 'This file could not be uploaded.';
      document.body.append(toast);
      continue;
    }
    const video = file.name.endsWith('.mp4'), shown = document.createElement(video ? 'video' : 'img');
    shown.style = 'width:40px;height:40px';
    attached.append(shown);
  }
  setTimeout(refresh, 300);
};
button.onclick = () => fetch('/i/api/graphql/abc/CreateTweet', {method: 'POST', body: JSON.stringify(
  {text: [...field.childNodes].map(node => node.textContent).join('\\n'), files: [...files.files].map(file => file.name)})});
</script>"""


def created(author=ME, number="555"):
    return json.dumps({"data": {"create_tweet": {"tweet_results": {"result": {
        "__typename": "Tweet", "rest_id": number, "legacy": {"full_text": "as X shows it"},
        "core": {"user_results": {"result": {"rest_id": author, "core": {"screen_name": "max", "name": "Max Owner"}}}}}}}}})


REFUSED = json.dumps({"errors": [{"message": "Status is a duplicate.", "code": 187}], "data": {}})
