(function(){
  var KEY="vz-open";
  var cards=[].slice.call(document.querySelectorAll("details.card"));
  try{
    var open=JSON.parse(localStorage.getItem(KEY)||"[]");
    cards.forEach(function(c){ if(open.indexOf(c.id)>-1) c.open=true; });
  }catch(e){}
  cards.forEach(function(c){
    c.addEventListener("toggle",function(){
      try{
        localStorage.setItem(KEY,JSON.stringify(
          cards.filter(function(x){return x.open}).map(function(x){return x.id})
        ));
      }catch(e){}
    });
  });

  var btn=document.querySelector(".theme");
  if(!btn) return;
  function current(){
    var chosen=document.documentElement.getAttribute("data-theme");
    if(chosen) return chosen;
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  btn.addEventListener("click",function(){
    var next=current()==="dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme",next);
    try{ localStorage.setItem("vz-theme",next); }catch(e){}
  });
})();
