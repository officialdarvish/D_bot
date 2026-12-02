'use client';
import {Area,AreaChart,CartesianGrid,ResponsiveContainer,Tooltip,XAxis,YAxis} from 'recharts';
const tomanChart=(value:number)=>Math.round(Number(value||0)/1000).toLocaleString('en-US');
export default function RevenueChart({data,ticks}:{data:{date:string;label:string;sales:number}[];ticks:string[]}) {
 return (<ResponsiveContainer width="100%" height="100%" debounce={80}>
              <AreaChart data={data} margin={{ left: 12, right: 24, top: 8, bottom: 8 }}>
                <defs>
                  <linearGradient id="revenue-fill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#92cfff" stopOpacity={0.55} />
                    <stop offset="62%" stopColor="#888eea" stopOpacity={0.2} />
                    <stop offset="100%" stopColor="#888eea" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="revenue-stroke">
                    <stop offset="0%" stopColor="#96e2ff" />
                    <stop offset="100%" stopColor="#c1b2ff" />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="rgba(182,204,255,.15)" vertical={false} />
                <XAxis dataKey="label" ticks={ticks} interval="preserveStartEnd" padding={{left:8,right:12}} minTickGap={18} tick={(props:any)=><text x={props.x} y={props.y+14} textAnchor={props.payload.value===ticks[ticks.length-1]?'end':props.payload.value===ticks[0]?'start':'middle'} fill="#aab4c8" fontSize={12}>{props.payload.value}</text>} axisLine={false} tickLine={false} />
                <YAxis tick={{ fill: '#aab4c8', fontSize: 12 }} axisLine={false} tickLine={false} tickFormatter={(v) => tomanChart(Number(v))} />
                <Tooltip contentStyle={{ background: '#192848', border: '1px solid rgba(166,194,255,.35)', borderRadius: 12 }} formatter={(value) => `${tomanChart(Number(value))} × 1,000 Toman`} />
                <Area type="monotone" dataKey="sales" stroke="url(#revenue-stroke)" strokeWidth={3} fill="url(#revenue-fill)" dot={false} activeDot={{ r: 7 }} isAnimationActive={false} />
              </AreaChart>
            </ResponsiveContainer>);
}
