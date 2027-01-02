/* V3 pure spreadsheet editing helpers. No eval, macros or network services. */
export const STYLE_DEFAULT={
  bold:false,italic:false,align:"left",fill:"#FFFFFF",color:"#1E293B",number_format:"general"
};
export const NUMBER_FORMATS=["general","number","integer","gbp","usd","eur","percent"];
const EDIT_MAX_ROWS=100000, EDIT_MAX_COLS=256;
function _colToLetter(col){
  let n=col+1,out="";
  while(n>0){const rem=(n-1)%26;out=String.fromCharCode(65+rem)+out;n=Math.floor((n-1)/26);}
  return out;
}
function _letterToCol(label){
  if(!/^[A-Z]{1,3}$/.test(label))return -1;
  let col=0;
  for(const ch of label)col=col*26+(ch.charCodeAt(0)-64);
  return col-1;
}
function _parseAddr(address){
  const m=/^([A-Z]{1,3})([1-9][0-9]{0,6})$/.exec(String(address||""));
  if(!m)return null;
  const col=_letterToCol(m[1]),row=Number(m[2])-1;
  if(col<0||col>=EDIT_MAX_COLS||row<0||row>=EDIT_MAX_ROWS)return null;
  return {colLabel:m[1],row,col};
}

export function styleAt(sheet,address){
  return {...STYLE_DEFAULT,...(sheet.cell_styles?.[address]||{})};
}
export function applyCellStyle(sheet,address,patch){
  if(!_parseAddr(address))throw Error("Outside the editable grid.");
  const merged={...styleAt(sheet,address),...patch};
  if(!NUMBER_FORMATS.includes(merged.number_format)||
     !["left","center","right"].includes(merged.align)||
     !/^#[\da-f]{6}$/i.test(merged.fill)||!/^#[\da-f]{6}$/i.test(merged.color)||
     typeof merged.bold!=="boolean"||typeof merged.italic!=="boolean")
    throw Error("Invalid cell style.");
  const styles={...(sheet.cell_styles||{})};
  styles[address]=merged;
  if(Object.keys(styles).length>500)throw Error("Maximum 500 styled cells.");
  sheet.cell_styles=styles;
  return merged;
}
export function setColumnRule(sheet,rule){
  const column=String(rule?.column||"");
  const colIdx=_letterToCol(column);
  if(colIdx<0||colIdx>=EDIT_MAX_COLS)throw Error("Choose a valid column A–"+_colToLetter(EDIT_MAX_COLS-1)+".");
  if(!["list","whole","decimal"].includes(rule.kind))throw Error("Unsupported validation rule.");
  const result={column,kind:rule.kind,options:[],min_value:null,max_value:null};
  if(rule.kind==="list"){
    const options=String(rule.options||"").split(",").map(x=>x.trim()).filter(Boolean);
    if(!options.length||options.length>10||new Set(options).size!==options.length||
       options.some(x=>x.length>40||/[=\r\n"]/.test(x))||options.join(",").length>240)
      throw Error("Enter 1–10 unique, short list choices without formulas.");
    result.options=options;
  }else{
    const min=Number(rule.min_value),max=Number(rule.max_value);
    if(!Number.isFinite(min)||!Number.isFinite(max)||min>max||
       Math.abs(min)>1e9||Math.abs(max)>1e9||
       (rule.kind==="whole"&&(!Number.isInteger(min)||!Number.isInteger(max))))
      throw Error("Enter valid ordered numeric bounds.");
    result.min_value=min;result.max_value=max;
  }
  sheet.validations=[...(sheet.validations||[]).filter(x=>x.column!==column),result];
  return result;
}
export function validateEntry(sheet,rowIndex,colIndex,value){
  if(rowIndex===0||value==null||value==="")return null;
  const letter=_colToLetter(colIndex);
  const rule=(sheet.validations||[]).find(x=>x.column===letter);
  if(!rule)return null;
  if(typeof value==="string"&&value.startsWith("="))
    return "Formulas cannot be entered in validated columns.";
  if(rule.kind==="list"){
    return rule.options.includes(String(value))?null:
      "Choose an allowed value for column "+letter+".";
  }
  const num=typeof value==="number"?value:Number(value);
  if(typeof value==="boolean"||!Number.isFinite(num)||(rule.kind==="whole"&&!Number.isInteger(num))||
     num<rule.min_value||num>rule.max_value)
    return "Value must satisfy the numeric validation rule for "+letter+".";
  return null;
}
export function filterIndices(sheet,column,search){
  const index=Number(column),query=String(search||"").toLocaleLowerCase();
  if(!Number.isInteger(index)||index<0||index>=EDIT_MAX_COLS)throw Error("Choose a valid column.");
  const shown=[];
  for(let r=0;r<sheet.rows.length;r++){
    if(r===0||!query||String(sheet.rows[r]?.[index]??"").toLocaleLowerCase().includes(query))
      shown.push(r);
  }
  return shown; // non-destructive view only, no data mutation
}
export function sortSheetRows(sheet,column,descending=false){
  const index=Number(column);
  if(!Number.isInteger(index)||index<0||index>=EDIT_MAX_COLS)throw Error("Choose a valid column.");
  if(sheet.rows.some(row=>row.some(v=>typeof v==="string"&&v.startsWith("="))))
    throw Error("Sorting worksheets with formulas is disabled in v3 to avoid changing cell references.");
  const data=sheet.rows.slice(1).map((row,i)=>({row,source:i+1}));
  function compare(a,b){
    const x=a.row[index],y=b.row[index];
    const blank=v=>v==null||v==="";
    if(blank(x)!==blank(y))return blank(x)?1:-1; // blanks last both directions
    let order=0;
    if(typeof x==="number"&&typeof y==="number")order=x-y;
    else order=String(x??"").localeCompare(String(y??""),undefined,{numeric:true,sensitivity:"base"});
    return (descending?-order:order)||a.source-b.source;
  }
  data.sort(compare);
  const sourceToTarget=new Map(data.map((item,i)=>[item.source,i+1]));
  const styles={};
  for(const [address,style] of Object.entries(sheet.cell_styles||{})){
    const found=_parseAddr(address);
    if(!found)continue;
    const original=found.row;
    const moved=original===0?0:(sourceToTarget.get(original)??original);
    styles[found.colLabel+String(moved+1)]=style;
  }
  sheet.rows=[sheet.rows[0]||[],...data.map(entry=>entry.row)];
  if(sheet.cell_styles)sheet.cell_styles=styles;
  return sheet;
}
