PAGE = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>影子评审</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,-apple-system,sans-serif;background:#faf8f5;color:#1a2332;line-height:1.6}
a{color:#0d7c6c;text-decoration:none}a:hover{text-decoration:underline}
button{cursor:pointer;padding:6px 14px;border:1px solid #0d7c6c;background:#0d7c6c;color:#fff;border-radius:4px;font-size:14px}
button:hover{background:#0a6358}button:disabled{opacity:.5;cursor:not-allowed}
button.sec{background:#fff;color:#1a2332;border-color:#999}button.sec:hover{background:#eee}
input,select{padding:6px 10px;border:1px solid #ccc;border-radius:4px;font-size:14px;width:100%}
input:focus,select:focus{outline:2px solid #0d7c6c;border-color:#0d7c6c}
label{display:block;font-size:13px;color:#555;margin-bottom:2px}
.fg{margin-bottom:12px}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{padding:8px 10px;text-align:left;border-bottom:1px solid #e8e4df}
th{background:#f0ece6;font-weight:600;white-space:nowrap}
tr:hover td{background:#f7f5f0}
.tag{display:inline-block;padding:2px 8px;border-radius:3px;font-size:12px;font-weight:600}
.tag-pass{background:#d4edda;color:#155724}.tag-hold{background:#fff3cd;color:#856404}
.tag-esc{background:#f8d7da;color:#721c24}.tag-blind{background:#e2e3e5;color:#383d41}
.tag-live{background:#cce5ff;color:#004085}
.msg{padding:10px 14px;border-radius:4px;margin-bottom:12px;font-size:14px}
.msg-err{background:#f8d7da;color:#721c24;border:1px solid #f5c6cb}
.msg-ok{background:#d4edda;color:#155724;border:1px solid #c3e6cb}
.msg-info{background:#e2e3e5;color:#383d41;border:1px solid #d6d8db}
.ov-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:12px;margin-bottom:16px}
.ov-card{background:#fff;border:1px solid #e8e4df;border-radius:6px;padding:14px;text-align:center}
.ov-card .num{font-size:28px;font-weight:700;color:#0d7c6c}.ov-card .lbl{font-size:13px;color:#666;margin-top:4px}
.pager{display:flex;gap:8px;align-items:center;margin-top:12px;font-size:14px}
.pager button{padding:4px 12px}
.tw{overflow-x:auto;-webkit-overflow-scrolling:touch}
.kv{display:grid;grid-template-columns:140px 1fr;gap:4px 12px;font-size:14px;margin-bottom:12px}
.kv dt{color:#666;font-weight:600}.kv dd{word-break:break-all}
.findings{font-size:13px;background:#f9f7f3;border:1px solid #e8e4df;border-radius:4px;padding:10px;margin-top:8px}
.findings li{margin-bottom:4px}
@media(max-width:768px){.ov-grid{grid-template-columns:repeat(2,1fr)}.kv{grid-template-columns:1fr}}
</style></head><body>
<div id="app"></div>
<script>
(function(){
"use strict";
var T=null,R=null,AB=null,SEQ=0;
var app=document.getElementById("app");
function h(t,a,c){var e=document.createElement(t);if(a)Object.keys(a).forEach(function(k){if(k==="textContent")e.textContent=a[k];else e.setAttribute(k,a[k])});if(c!=null)(Array.isArray(c)?c:[c]).forEach(function(n){if(n instanceof Node)e.appendChild(n);else e.appendChild(document.createTextNode(String(n)))});return e}
function clear(){SEQ++;if(AB)AB.abort();AB=null;app.textContent=""}
function msg(t,c){return h("div",{class:"msg msg-"+c},t)}
function api(path,opts){
  opts=opts||{};
  var seq=++SEQ;
  var ctrl=new AbortController();AB=ctrl;
  var hdr={"Authorization":"Bearer "+T};
  var body=opts.body;
  if(body){hdr["Content-Type"]="application/json";body=JSON.stringify(body)}
  var method=opts.method||"GET";
  var init={method:method,headers:hdr,signal:ctrl.signal};
  if(body&&method!=="GET")init.body=body;
  return fetch(path,init).then(function(r){
    if(seq!==SEQ)throw new Error("stale");
    if(r.status===401){T=null;R=null;throw new Error("401")}
    if(r.status===403)throw new Error("403");
    if(r.status===409)throw new Error("409");
    if(!r.ok)throw new Error("HTTP "+r.status);
    return r.json();
  }).finally(function(){if(seq===SEQ)AB=null});
}
function showLogin(){
  clear();
  var wrap=h("div",{style:"max-width:360px;margin:80px auto;padding:24px;background:#fff;border-radius:8px;border:1px solid #e8e4df"});
  wrap.appendChild(h("h2",{style:"margin-bottom:16px;color:#1a2332"},"影子评审控制台"));
  var errBox=h("div");wrap.appendChild(errBox);
  var fg=h("div",{class:"fg"});
  var lb=h("label",{for:"tk"},"访问令牌");fg.appendChild(lb);
  var inp=h("input",{id:"tk",type:"password",placeholder:"输入管理或只读令牌"});fg.appendChild(inp);
  wrap.appendChild(fg);
  var btn=h("button",{type:"button"},"登录");
  btn.addEventListener("click",function(){
    var v=inp.value.trim();if(!v){errBox.textContent="";errBox.appendChild(msg("请输入令牌","err"));return}
    T=v;
    api("/api/policy").then(function(p){R=p;route()}).catch(function(e){
      T=null;
      errBox.textContent="";
      errBox.appendChild(msg(e.message==="403"?"无权访问":e.message==="409"?"版本冲突，请重试":"登录失败，请检查令牌","err"));
    });
  });
  inp.addEventListener("keydown",function(e){if(e.key==="Enter")btn.click()});
  wrap.appendChild(btn);
  app.appendChild(wrap);
}
function nav(){
  var bar=h("nav",{style:"background:#1a2332;padding:10px 20px;display:flex;align-items:center;gap:16px;flex-wrap:wrap"});
  bar.appendChild(h("span",{style:"color:#fff;font-weight:700;font-size:16px"},"影子评审"));
  var links=[["#overview","运行概览"],["#reviews","评审列表"],["#policy","项目配置"]];
  var cur=location.hash||"#overview";
  links.forEach(function(l){
    var a=h("a",{href:l[0],style:"color:#a0d2c8;font-size:14px"},l[1]);
    if(cur===l[0]||cur.startsWith("#review/"))a.setAttribute("aria-current","page");
    bar.appendChild(a);
  });
  var sp=h("span",{style:"flex:1"});bar.appendChild(sp);
  bar.appendChild(h("span",{style:"color:#8899aa;font-size:13px"},R.role==="admin"?"管理员":"只读"));
  var out=h("button",{style:"background:#334;color:#ccc;border-color:#556;font-size:13px;padding:4px 10px"},"退出");
  out.addEventListener("click",function(){T=null;R=null;clear();showLogin()});
  bar.appendChild(out);
  return bar;
}
function route(){
  clear();
  if(!T||!R){showLogin();return}
  app.appendChild(nav());
  var hash=location.hash||"#overview";
  var body=h("div",{style:"padding:20px;max-width:1100px;margin:0 auto"});
  app.appendChild(body);
  if(hash==="#overview")pageOverview(body);
  else if(hash==="#policy")pagePolicy(body);
  else if(hash.startsWith("#review/"))pageDetail(body,decodeURIComponent(hash.slice(8)));
  else pageReviews(body);
  if(!app.querySelector('[aria-current]')){
    var links=bar.querySelectorAll('a[href^="#"]');
    if(links.length)links[0].setAttribute("aria-current","page");
  }
}
function pageOverview(el){
  el.appendChild(h("h2",{},"概览"));
  api("/api/overview").then(function(d){
    var grid=h("div",{class:"ov-grid"});
    var items=[["total","总任务"],["blind","盲评中"],["locked","已锁定"],["standard","标准"],["exempt","豁免"],["technical_pass","技术通过"],["would_submit","拟放行"],["merged","已合入"],["disagree","分歧"]];
    items.forEach(function(it){
      var c=h("div",{class:"ov-card"});
      c.appendChild(h("div",{class:"num"},d[it[0]]!=null?String(d[it[0]]):"暂无数据"));
      c.appendChild(h("div",{class:"lbl"},it[1]));
      grid.appendChild(c);
    });
    el.appendChild(grid);
    var fr=d.false_release||{};
    var fh=d.false_hold||{};
    var tbl=h("div",{style:"margin-top:16px"});
    tbl.appendChild(h("h3",{style:"margin-bottom:8px"},"独立人工初判对照"));
    tbl.appendChild(msg("缺二次裁决与 P0/P1 真值，不能显示正式试点达标","info"));
    var t=h("table");
    var thead=h("thead");var tr=h("tr");
    ["指标","分子","分母","口径"].forEach(function(c){tr.appendChild(h("th",{},c))});
    thead.appendChild(tr);t.appendChild(thead);
    var tb=h("tbody");
    [["误放行",fr,"已锁普通拟放行中人工判HOLD"],["误拦截",fh,"AI判拦截但人工放行"]].forEach(function(row){
      var r=h("tr");
      r.appendChild(h("td",{},row[0]));
      r.appendChild(h("td",{},row[1].num!=null?String(row[1].num):"暂无数据"));
      r.appendChild(h("td",{},row[1].den!=null?(row[1].den?String(row[1].den):"无样本"):"暂无数据"));
      r.appendChild(h("td",{},row[2]));
      tb.appendChild(r);
    });
    t.appendChild(tb);tbl.appendChild(t);el.appendChild(tbl);
    var dr=h("p",{style:"margin-top:16px"},h("a",{href:"#reviews"},"→ 进入评审列表"));
    el.appendChild(dr);
  }).catch(function(e){el.appendChild(msg("加载失败: "+e.message,"err"))});
}
function pagePolicy(el){
  el.appendChild(h("h2",{},"策略配置"));
  api("/api/policy").then(function(p){
    R=p;
    var dl=h("dl",{class:"kv"});
    [["项目",p.project],["模式",p.mode],["策略版本",String(p.policy_version)],["自动合入",p.auto_merge?"开启":"关闭"],["写回",p.writeback?"开启":"关闭"],["验证类型",p.verify_type],["允许分支",(p.allow_branches||[]).join(", ")||"未配置允许分支"],["拒绝分支",(p.deny_branches||[]).join(", ")||"无"],["豁免ID",(p.exempt_ids||[]).join(", ")||"无"]].forEach(function(kv){
      dl.appendChild(h("dt",{},kv[0]));dl.appendChild(h("dd",{},String(kv[1])));
    });
    el.appendChild(dl);
    if(R.role==="admin"){
      var form=h("div",{style:"margin-top:20px;padding:16px;background:#fff;border:1px solid #e8e4df;border-radius:6px"});
      form.appendChild(h("h3",{style:"margin-bottom:12px"},"修改策略"));
      var errB=h("div");form.appendChild(errB);
      var okB=h("div");form.appendChild(okB);
      var fg1=h("div",{class:"fg"});
      var lb1=h("label",{for:"sel_am"},"自动合入");fg1.appendChild(lb1);
      var sel1=h("select",{id:"sel_am"});
      sel1.appendChild(h("option",{value:"true"},"开启"));
      sel1.appendChild(h("option",{value:"false"},"关闭"));
      sel1.value=p.auto_merge?"true":"false";
      fg1.appendChild(sel1);form.appendChild(fg1);
      var fg2=h("div",{class:"fg"});
      var lb2=h("label",{for:"sel_wb"},"写回");fg2.appendChild(lb2);
      var sel2=h("select",{id:"sel_wb"});
      sel2.appendChild(h("option",{value:"true"},"开启"));
      sel2.appendChild(h("option",{value:"false"},"关闭"));
      sel2.value=p.writeback?"true":"false";
      fg2.appendChild(sel2);form.appendChild(fg2);
      var btn=h("button",{},"提交修改");
      btn.addEventListener("click",function(){
        errB.textContent="";okB.textContent="";
        var am=sel1.value==="true",wb=sel2.value==="true";
        if(!confirm("确认将自动合入设为"+(am?"开启":"关闭")+"、写回设为"+(wb?"开启":"关闭")+"？"))return;
        api("/api/policy",{method:"PUT",body:{version:p.policy_version,auto_merge:am,writeback:wb}}).then(function(){
          okB.appendChild(msg("策略已更新","ok"));
          api("/api/policy").then(function(np){R=np;route()});
        }).catch(function(e){errB.appendChild(msg(e.message==="409"?"版本冲突，请刷新后重试":"提交失败: "+e.message,"err"))});
      });
      form.appendChild(btn);
      var btnE=h("button",{class:"sec",style:"margin-top:8px;background:#f8d7da;color:#721c24;border-color:#f5c6cb"},"紧急停用");
      btnE.addEventListener("click",function(){
        if(!confirm("确认紧急停用：同时关闭自动合入与写回？"))return;
        errB.textContent="";okB.textContent="";
        api("/api/policy",{method:"PUT",body:{version:p.policy_version,auto_merge:false,writeback:false}}).then(function(){
          okB.appendChild(msg("已紧急停用","ok"));
          api("/api/policy").then(function(np){R=np;route()});
        }).catch(function(e){errB.appendChild(msg(e.message==="409"?"版本冲突，请刷新后重试":"操作失败: "+e.message,"err"))});
      });
      form.appendChild(btnE);
      el.appendChild(form);
    }
  }).catch(function(e){el.appendChild(msg("加载失败: "+e.message,"err"))});
}
function pageReviews(el){
  el.appendChild(h("h2",{},"评审列表"));
  var filt=h("div",{style:"display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px;align-items:flex-end"});
  var fgQ=h("div",{style:"flex:1;min-width:180px"});
  fgQ.appendChild(h("label",{for:"q"},"搜索"));
  var iq=h("input",{id:"q",placeholder:"Change号或需求号"});fgQ.appendChild(iq);filt.appendChild(fgQ);
  var fgS=h("div",{style:"min-width:140px"});
  fgS.appendChild(h("label",{for:"st"},"状态"));
  var isel=h("select",{id:"st"});
  ["","WAITING_MODEL","WAITING_CI","RETRYING","HUMAN_REVIEW"].forEach(function(s){
    isel.appendChild(h("option",{value:s},s||"全部"));
  });
  fgS.appendChild(isel);filt.appendChild(fgS);
  var btnS=h("button",{},"搜索");filt.appendChild(btnS);
  el.appendChild(filt);
  var listB=h("div");el.appendChild(listB);
  function load(page){
    var q=iq.value.trim(),st=isel.value;
    var url="/api/reviews?page="+(page||1);
    if(q)url+="&q="+encodeURIComponent(q);
    if(st)url+="&state="+encodeURIComponent(st);
    api(url).then(function(d){
      listB.textContent="";
      if(!d.items||d.items.length===0){listB.appendChild(msg("暂无数据","info"));return}
      var tw=h("div",{class:"tw"});
      var t=h("table");
      var thead=h("thead");var tr=h("tr");
      ["项目","Change","Patch Set","需求号","分支","提交人","状态","人工意见","版本","操作"].forEach(function(c){tr.appendChild(h("th",{},c))});
      thead.appendChild(tr);t.appendChild(thead);
      var tb=h("tbody");
      d.items.forEach(function(it){
        var r=h("tr");
        r.appendChild(h("td",{},it.project||"暂无数据"));
        r.appendChild(h("td",{},it.change!=null?String(it.change):"暂无数据"));
        r.appendChild(h("td",{},it.patch_set!=null?String(it.patch_set):"暂无数据"));
        r.appendChild(h("td",{},it.requirement_id||"暂无数据"));
        r.appendChild(h("td",{},it.branch||"暂无数据"));
        r.appendChild(h("td",{},it.uploader_id||"暂无数据"));
        var stTag=h("span",{class:"tag tag-"+(it.state==="BLIND"?"blind":it.state==="HOLD"?"hold":it.state==="APPROVED"||it.state==="MERGED"?"pass":"live")},it.state||"暂无数据");
        if(it.would_submit)stTag.appendChild(h("span",{style:"margin-left:4px;font-size:11px"},"拟放行"));
        r.appendChild(h("td",{},stTag));
        r.appendChild(h("td",{},it.human||"暂无数据"));
        r.appendChild(h("td",{},it.version!=null?String(it.version):"暂无数据"));
        var actTd=h("td");
        var lnk=h("a",{href:"#review/"+encodeURIComponent(it.id)},"详情");
        actTd.appendChild(lnk);
        r.appendChild(actTd);
        tb.appendChild(r);
      });
      t.appendChild(tb);tw.appendChild(t);listB.appendChild(tw);
      var pager=h("div",{class:"pager"});
      if(page>1){var pb=h("button",{class:"sec"},"上一页");pb.addEventListener("click",function(){load(page-1)});pager.appendChild(pb)}
      pager.appendChild(h("span",{},"第 "+d.page+" 页，共 "+Math.ceil(d.total/20)+" 页"));
      if(d.page*20<d.total){var nb=h("button",{class:"sec"},"下一页");nb.addEventListener("click",function(){load(page+1)});pager.appendChild(nb)}
      listB.appendChild(pager);
    }).catch(function(e){listB.textContent="";listB.appendChild(msg("加载失败: "+e.message,"err"))});
  }
  btnS.addEventListener("click",function(){load(1)});
  iq.addEventListener("keydown",function(e){if(e.key==="Enter")load(1)});
  load(1);
}
function pageDetail(el,id){
  el.appendChild(h("h2",{},"评审详情"));
  var back=h("p",{style:"margin-bottom:12px"},h("a",{href:"#reviews"},"← 返回列表"));
  el.appendChild(back);
  var detailB=h("div");el.appendChild(detailB);
  var actionB=h("div");el.appendChild(actionB);
  function loadDetail(){
    detailB.textContent="";actionB.textContent="";
    api("/api/reviews/"+encodeURIComponent(id)).then(function(d){
      var dl=h("dl",{class:"kv"});
      [["ID",d.id],["项目",d.project],["Change",String(d.change)],["Patch Set",String(d.patch_set)],["Revision",d.revision_sha],["Base",d.base_sha],["分支",d.branch],["上传者",d.uploader_id],["代次",String(d.generation)],["版本",String(d.version)],["需求号",d.requirement_id||""],["构建分支",d.build_branch||""],["已接管",d.taken?"是":"否"],["创建时间",new Date(d.created*1000).toLocaleString()],["更新时间",new Date(d.updated*1000).toLocaleString()],["状态",d.state],["路由",d.route],["人工结论",d.human||"未设"]].forEach(function(kv){
        dl.appendChild(h("dt",{},kv[0]));dl.appendChild(h("dd",{},String(kv[1])));
      });
      detailB.appendChild(dl);
      if(d.result){
        var res=d.result;
        detailB.appendChild(h("h3",{style:"margin:16px 0 8px"},"评审结果"));
        var rdl=h("dl",{class:"kv"});
        [["结论",res.verdict||"暂无数据"],["风险",res.risk||"暂无数据"],["CI通过",res.ci_ok!=null?(res.ci_ok?"是":"否"):"暂无数据"],["拟放行",res.would_submit!=null?(res.would_submit?"是":"否"):"暂无数据"]].forEach(function(kv){
          rdl.appendChild(h("dt",{},kv[0]));rdl.appendChild(h("dd",{},String(kv[1])));
        });
        detailB.appendChild(rdl);
        if(res.context_summary){
          var cs=res.context_summary;
          var csParts=['调用链上下文'];
          if(cs.groups!=null)csParts.push('分组数 '+cs.groups);
          if(cs.nodes!=null)csParts.push('片段数 '+cs.nodes);
          if(cs.bytes!=null)csParts.push('UTF-8字节数 '+cs.bytes);
          detailB.appendChild(h('p',{style:'margin:8px 0;font-size:13px;color:#555'},csParts.join('，')));
          var gateReasons=[];
          var gateMap={ambiguous:'歧义',unresolved:'未解析',truncated:'已截断',dynamic:'动态',sensitive:'敏感',depth_limit:'深度限制',no_anchor:'无锚点',risk_pattern:'风险模式',xml_change:'XML变更',removed_lines:'已删除行'};
          var gateKeys=['ambiguous','unresolved','truncated','dynamic','sensitive','depth_limit','no_anchor','risk_pattern','xml_change','removed_lines'];
          gateKeys.forEach(function(gk){if(Array.isArray(cs.gates)&&cs.gates.indexOf(gk)>=0)gateReasons.push(gateMap[gk]||gk)});
          if(gateReasons.length){
            var gateBox=h('div',{class:'findings'});
            gateBox.appendChild(h('strong',{},'门禁原因'));
            var gateUl=h('ul',{style:'margin-top:6px;padding-left:18px'});
            gateReasons.forEach(function(gr){gateUl.appendChild(h('li',{},gr))});
            gateBox.appendChild(gateUl);
            detailB.appendChild(gateBox);
          }
        }
        if(res.findings&&res.findings.length){
          var fl=h("div",{class:"findings"});
          fl.appendChild(h("strong",{},"发现摘要"));
          var ul=h("ul",{style:"margin-top:6px;padding-left:18px"});
          res.findings.forEach(function(f){
            if(typeof f==="string"){ul.appendChild(h("li",{},f))}
            else{var txt=(f.path||"")+(f.line!=null?":"+f.line:"")+(f.severity?" ["+f.severity+"]":"");if(f.kind)txt+=(txt?" ":"")+"{"+f.kind+"}";if(f.explanation)txt+=(txt?" — ":"")+f.explanation;if(f.suggestion)txt+=(txt?" | 建议: ":"建议: ")+f.suggestion;ul.appendChild(h("li",{},txt||"暂无数据"))}
          });
          fl.appendChild(ul);detailB.appendChild(fl);
        }
      } else if(d.state==="BLIND"||d.state==="PENDING"||d.state==="REVIEWING"){
        detailB.appendChild(msg("等待评审结果","info"));
      } else {
        detailB.appendChild(msg("暂无评审结果","info"));
      }
      if(R.role==="admin"){
        var af=h("div",{style:"margin-top:20px;padding:16px;background:#fff;border:1px solid #e8e4df;border-radius:6px"});
        af.appendChild(h("h3",{style:"margin-bottom:12px"},"管理操作"));
        var aErr=h("div");af.appendChild(aErr);
        var aOk=h("div");af.appendChild(aOk);
        var fgR=h("div",{class:"fg"});
        fgR.appendChild(h("label",{for:"reason"},"原因（必填）"));
        var iR=h("input",{id:"reason",placeholder:"输入操作原因"});fgR.appendChild(iR);af.appendChild(fgR);
        var actions=[];
        if(!d.human){
          ["PASS","HOLD","ESCALATE"].forEach(function(a){actions.push([a,"人工结论: "+a])});
        }
        if(!d.taken)actions.push(["takeover","接管"]);
        else actions.push(["release","释放"]);
        actions.push(["retry","重评"]);
        if(d.result)actions.push(["explain","请求解释"]);
        var btnRow=h("div",{style:"display:flex;gap:8px;flex-wrap:wrap"});
        var pendingReq={};
        var busy=false;
        actions.forEach(function(act){
          var b=h("button",{class:act[0]==="PASS"?"":"sec"},act[1]);
          b.addEventListener("click",function(){
            if(busy)return;
            var reason=iR.value.trim();
            if(!reason){aErr.textContent="";aErr.appendChild(msg("原因必填","err"));return}
            if(["PASS","HOLD","ESCALATE"].indexOf(act[0])>=0){
              if(!confirm("确认提交人工结论 "+act[0]+"？此操作锁定前需确认。"))return;
            }
            var key=act[0]+"|"+d.version+"|"+reason;
            var rid=pendingReq[key];
            if(!rid){rid=crypto.randomUUID();pendingReq[key]=rid}
            busy=true;
            var btns=btnRow.querySelectorAll("button");
            btns.forEach(function(bb){bb.disabled=true});
            api("/api/reviews/"+encodeURIComponent(id)+"/actions",{method:"POST",body:{action:act[0],version:d.version,request_id:rid,reason:reason}}).then(function(){
              aOk.textContent="";aOk.appendChild(msg("操作成功","ok"));
              delete pendingReq[key];
              setTimeout(function(){loadDetail()},500);
            }).catch(function(e){
              aErr.textContent="";
              if(e.message==="stale")return;
              aErr.appendChild(msg(e.message==="409"?"版本冲突，请刷新后重试":"操作失败: "+e.message,"err"));
            }).finally(function(){
              busy=false;
              var btns2=btnRow.querySelectorAll("button");
              btns2.forEach(function(bb){bb.disabled=false});
            });
          });
          btnRow.appendChild(b);
        });
        af.appendChild(btnRow);
        actionB.appendChild(af);
      }
    }).catch(function(e){detailB.appendChild(msg("加载失败: "+e.message,"err"))});
  }
  loadDetail();
}
window.addEventListener("hashchange",route);
if(!T){showLogin()}else{route()}
})();
</script></body></html>"""
