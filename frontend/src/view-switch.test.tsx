// @vitest-environment jsdom
import {afterEach, expect, test, vi} from "vitest";
import {act, cleanup, fireEvent, render, screen, waitFor} from "@testing-library/react";
import {App} from "./main";

afterEach(()=>{cleanup();vi.unstubAllGlobals()});

test("switching views clears the selected shipment and displayed customer token",async()=>{
 const reply=(value:unknown)=>Promise.resolve({ok:true,json:async()=>value});
 vi.stubGlobal("fetch",vi.fn((url:string)=>{
  if(url.startsWith("/api/shipments"))return reply({items:[{awb:"TEST-AWB",conversation_id:"one",state:"awaiting_response",language:"en"}],total:1});
  if(url==="/api/metrics")return reply({total:1,contacted:1});
  if(url.endsWith("/customer-token"))return reply({token:"temporary-demo-token"});
  return reply({awb:"TEST-AWB",state:"awaiting_response",messages:[],timeline:[],operations:[]});
 }));
 render(<App/>);
 fireEvent.change(screen.getByLabelText("Access token"),{target:{value:"operator"}});
 fireEvent.click(screen.getByText("Continue"));
 fireEvent.click(await screen.findByText("TEST-AWB"));
 fireEvent.click(await screen.findByText("Create customer access"));
 expect(await screen.findByText("temporary-demo-token")).toBeTruthy();
 fireEvent.click(screen.getByText("Customer chat"));
 fireEvent.click(screen.getByText("Operations"));
 fireEvent.change(screen.getByLabelText("Access token"),{target:{value:"operator"}});
 fireEvent.click(screen.getByText("Continue"));
 await waitFor(()=>expect(screen.getByText("TEST-AWB")).toBeTruthy());
 expect(screen.queryByText("temporary-demo-token")).toBeNull();
 expect(screen.queryByText("Create customer access")).toBeNull();
});

test("late shipment response cannot repopulate a switched view",async()=>{
 let finish:(value:unknown)=>void=()=>{};
 const pending=new Promise(resolve=>{finish=resolve});
 const reply=(value:unknown)=>Promise.resolve({ok:true,json:async()=>value});
 vi.stubGlobal("fetch",vi.fn((url:string)=>{
  if(url.startsWith("/api/shipments"))return reply({items:[{awb:"TEST-AWB",conversation_id:"one",state:"awaiting_response",language:"en"}],total:1});
  if(url==="/api/metrics")return reply({total:1,contacted:1});
  return pending;
 }));
 render(<App/>);
 fireEvent.change(screen.getByLabelText("Access token"),{target:{value:"operator"}});
 fireEvent.click(screen.getByText("Continue"));
 fireEvent.click(await screen.findByText("TEST-AWB"));
 fireEvent.click(screen.getByText("Customer chat"));
 await act(async()=>finish({ok:true,json:async()=>({awb:"STALE-DETAIL",state:"resolved",messages:[],timeline:[],operations:[]})}));
 fireEvent.click(screen.getByText("Operations"));
 fireEvent.change(screen.getByLabelText("Access token"),{target:{value:"operator"}});
 fireEvent.click(screen.getByText("Continue"));
 await screen.findByText("TEST-AWB");
 expect(screen.queryByText(/STALE-DETAIL/)).toBeNull();
});

test("late customer-token response is not shown for another shipment",async()=>{
 let finish:(value:unknown)=>void=()=>{};
 const pending=new Promise(resolve=>{finish=resolve});
 const reply=(value:unknown)=>Promise.resolve({ok:true,json:async()=>value});
 vi.stubGlobal("fetch",vi.fn((url:string)=>{
  if(url.startsWith("/api/shipments"))return reply({items:[{awb:"A",conversation_id:"one",state:"awaiting_response",language:"en"},{awb:"B",conversation_id:"two",state:"awaiting_response",language:"en"}],total:2});
  if(url==="/api/metrics")return reply({total:2,contacted:2});
  if(url.endsWith("/customer-token"))return pending;
  return reply({awb:url.endsWith("one")?"A":"B",state:"awaiting_response",messages:[],timeline:[],operations:[]});
 }));
 render(<App/>);
 fireEvent.change(screen.getByLabelText("Access token"),{target:{value:"operator"}});fireEvent.click(screen.getByText("Continue"));
 fireEvent.click(await screen.findByText("A"));fireEvent.click(await screen.findByText("Create customer access"));
 fireEvent.click(screen.getByText("B"));
 await act(async()=>finish({ok:true,json:async()=>({token:"late-token-for-a"})}));
 expect(screen.queryByText("late-token-for-a")).toBeNull();
});
