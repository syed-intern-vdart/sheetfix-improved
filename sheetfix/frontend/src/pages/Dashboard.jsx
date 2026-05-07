import { useState, useCallback } from 'react';
import { useDropzone } from 'react-dropzone';
import { PieChart, Pie, Cell, Tooltip, Legend, ResponsiveContainer } from 'recharts';
import { Upload, FileSpreadsheet, CheckCircle, AlertTriangle, Wrench, Download, MessageSquare, LogOut, Shield, X } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useNavigate, useSearchParams, Link } from 'react-router-dom';
import api from '../utils/api';

const PIE_COLORS = ['#22c55e','#f59e0b','#ef4444','#94a3b8'];

function Sidebar({ active }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const items = [
    { id:'upload', label:'Upload & Validate', icon:<Upload size={18}/> },
    { id:'correct', label:'Auto Correct', icon:<Wrench size={18}/> },
    { id:'download', label:'Download', icon:<Download size={18}/> },
    { id:'feedback', label:'Feedback', icon:<MessageSquare size={18}/> },
  ];
  return (
    <aside className="sidebar">
      <div className="sidebar-logo"><FileSpreadsheet size={24}/><span>SheetFix</span></div>
      <nav className="sidebar-nav">
        {items.map(i=>(
          <button key={i.id} className={`nav-item ${active===i.id?'active':''}`}
            onClick={()=>navigate(`/dashboard?tab=${i.id}`)}>
            {i.icon}{i.label}
          </button>
        ))}
        {user?.role==='admin' && (
          <Link to="/admin" className="nav-item admin-link"><Shield size={18}/>Admin Panel</Link>
        )}
      </nav>
      <div className="sidebar-user">
        <div className="user-avatar">{user?.username?.[0]?.toUpperCase()}</div>
        <div className="user-info">
          <span className="user-name">{user?.first_name || user?.username}</span>
          <span className="user-role">{user?.role}</span>
        </div>
        <button className="logout-btn" onClick={()=>{ logout(); navigate('/login'); }} title="Logout">
          <LogOut size={16}/>
        </button>
      </div>
    </aside>
  );
}

function PieChartCard({ data }) {
  if (!data) return null;
  const chartData = [
    { name:'Clean', value: data.clean },
    { name:'Auto-Fixable', value: data.auto_fixable },
    { name:'Flagged', value: data.flagged_only },
    { name:'Missing', value: data.missing },
  ].filter(d => d.value > 0);

  const total = chartData.reduce((s,d)=>s+d.value,0);

  return (
    <div className="pie-card">
      <h3>Data Quality Overview</h3>
      <ResponsiveContainer width="100%" height={260}>
        <PieChart>
          <Pie data={chartData} cx="50%" cy="50%" outerRadius={90} dataKey="value" label={({name,value})=>`${name}: ${((value/total)*100).toFixed(1)}%`}>
            {chartData.map((_,i)=><Cell key={i} fill={PIE_COLORS[i]}/>)}
          </Pie>
          <Tooltip formatter={(v)=>[v,' cells']}/>
          <Legend/>
        </PieChart>
      </ResponsiveContainer>
      <div className="pie-stats">
        {chartData.map((d,i)=>(
          <div key={i} className="stat-chip" style={{borderColor:PIE_COLORS[i]}}>
            <span className="stat-dot" style={{background:PIE_COLORS[i]}}/>
            <span>{d.name}: <b>{d.value}</b></span>
          </div>
        ))}
      </div>
    </div>
  );
}

function IssuesTable({ issues }) {
  const [filter, setFilter] = useState('all');
  const [currentPage, setCurrentPage] = useState(1);
  const itemsPerPage = 100;
  
  const filtered = filter==='all' ? issues : issues.filter(i=>filter==='auto'?i.auto_safe:!i.auto_safe);
  const totalPages = Math.ceil(filtered.length / itemsPerPage);
  const startIndex = (currentPage - 1) * itemsPerPage;
  const endIndex = startIndex + itemsPerPage;
  const currentItems = filtered.slice(startIndex, endIndex);
  
  const handleFilterChange = (newFilter) => {
    setFilter(newFilter);
    setCurrentPage(1);
  };
  
  return (
    <div className="issues-section">
      <div className="issues-header">
        <h3>Issues Found ({issues.length})</h3>
        <div className="filter-tabs">
          {['all','auto','flag'].map(f=>(
            <button key={f} className={`filter-tab ${filter===f?'active':''}`} onClick={()=>handleFilterChange(f)}>
              {f==='all'?'All':f==='auto'?'Auto-Fixable':'Flagged Only'}
            </button>
          ))}
        </div>
      </div>
      <div className="table-wrap">
        <table className="issues-table">
          <thead><tr><th>Row</th><th>Column</th><th>Value</th><th>Issue</th><th>Suggestion</th><th>Safe</th></tr></thead>
          <tbody>
            {currentItems.length===0 ? (
              <tr><td colSpan={6} className="no-data">No issues in this category</td></tr>
            ) : currentItems.map((iss,i)=>(
              <tr key={i} className={iss.auto_safe?'row-auto':'row-flag'}>
                <td>{iss.row}</td>
                <td><span className="col-badge">{iss.column}</span></td>
                <td><code>{iss.value||'—'}</code></td>
                <td>{iss.issue}</td>
                <td>{iss.suggestion||'—'}</td>
                <td>{iss.auto_safe?<span className="badge-green">✓ Safe</span>:<span className="badge-red">Manual</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {filtered.length > itemsPerPage && (
          <div className="pagination">
            <button 
              className="pagination-btn" 
              onClick={() => setCurrentPage(p => Math.max(1, p - 1))} 
              disabled={currentPage === 1}
            >
              Previous
            </button>
            <span className="pagination-info">
              Page {currentPage} of {totalPages} (Showing {startIndex + 1}-{Math.min(endIndex, filtered.length)} of {filtered.length})
            </span>
            <button 
              className="pagination-btn" 
              onClick={() => setCurrentPage(p => Math.min(totalPages, p + 1))} 
              disabled={currentPage === totalPages}
            >
              Next
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

function UploadTab() {
  const [report, setReport] = useState(null);
  const [preview, setPreview] = useState(null);
  const [columns, setColumns] = useState([]);
  const [rowCount, setRowCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [fileName, setFileName] = useState('');

  const onDrop = useCallback(async files => {
    const file = files[0]; if(!file) return;
    setError(''); setLoading(true); setFileName(file.name);
    const fd = new FormData(); fd.append('file', file);
    try {
      const { data } = await api.post('/csv/upload/', fd);
      setReport(data.report); setPreview(data.preview);
      setColumns(data.columns); setRowCount(data.row_count);
    } catch(e) { setError(e.response?.data?.error || 'Upload failed'); }
    finally { setLoading(false); }
  }, []);

  const { getRootProps, getInputProps, isDragActive } = useDropzone({ onDrop, accept: {'text/csv':[], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet':[], 'application/vnd.ms-excel':[]}, multiple:false });

  return (
    <div className="tab-content">
      <h2>Upload & Validate</h2>
      <p className="tab-desc">Upload your CSV or Excel file to detect data quality issues.</p>

      <div {...getRootProps()} className={`dropzone ${isDragActive?'drag-active':''} ${loading?'loading':''}`}>
        <input {...getInputProps()}/>
        {loading ? <><span className="spinner large"/><p>Analysing your file...</p></>
          : isDragActive ? <p>Drop it here!</p>
          : <><Upload size={40}/><p>Drag & drop a CSV / Excel file here</p><span>or click to browse</span></>}
      </div>

      {error && <div className="error-banner"><AlertTriangle size={16}/> {error}</div>}

      {report && (
        <>
          <div className="summary-grid">
            {[
              {label:'Total Rows', value:rowCount, color:'#6366f1'},
              {label:'Total Issues', value:report.summary.total_issues, color:'#f59e0b'},
              {label:'Auto-Fixable', value:report.summary.auto_fixable, color:'#22c55e'},
              {label:'Flagged Only', value:report.summary.flagged_only, color:'#ef4444'},
              {label:'Missing Values', value:report.summary.missing_values, color:'#94a3b8'},
            ].map(s=>(
              <div className="summary-card" key={s.label} style={{'--accent':s.color}}>
                <span className="summary-val" style={{color:s.color}}>{s.value}</span>
                <span className="summary-label">{s.label}</span>
              </div>
            ))}
          </div>

          <PieChartCard data={report.pie_chart}/>

          <div className="col-types">
            <h3>Detected Column Types</h3>
            <div className="col-type-grid">
              {Object.entries(report.summary.column_types).map(([col,type])=>(
                <div key={col} className="col-type-chip">
                  <span className="col-name">{col}</span>
                  <span className={`type-badge type-${type}`}>{type}</span>
                </div>
              ))}
            </div>
          </div>

          {report.issues?.length > 0 && <IssuesTable issues={report.issues}/>}

          {preview && (
            <div className="preview-section">
              <h3>Preview (first 5 rows)</h3>
              <div className="table-wrap">
                <table className="preview-table">
                  <thead><tr>{columns.map(c=><th key={c}>{c}</th>)}</tr></thead>
                  <tbody>{preview.map((row,i)=><tr key={i}>{columns.map(c=><td key={c}>{row[c]??''}</td>)}</tr>)}</tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function CorrectTab() {
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [fillRow, setFillRow] = useState(null);
  const [fillVal, setFillVal] = useState('');
  const [fillLoading, setFillLoading] = useState(false);

  const runCorrect = async () => {
    setError(''); setLoading(true);
    try {
      const { data } = await api.post('/csv/auto-correct/');
      setResult(data);
    } catch(e) { setError(e.response?.data?.error || 'Auto-correct failed'); }
    finally { setLoading(false); }
  };

  const fillNull = async (rowIndex, column) => {
    setFillLoading(true);
    try {
      const { data } = await api.post('/csv/fill-null/', { row_index:rowIndex, column, value:fillVal });
      setResult(r=>({...r, corrected_preview:data.updated_preview,
        null_rows:r.null_rows.filter(n=>!(n.row_index===rowIndex&&n.column===column))}));
      setFillRow(null); setFillVal('');
    } catch(e) { alert(e.response?.data?.error || 'Fill failed'); }
    finally { setFillLoading(false); }
  };

  return (
    <div className="tab-content">
      <h2>Auto Correct</h2>
      <p className="tab-desc">Apply safe, high-confidence corrections. Phone numbers, names and IDs are never touched.</p>

      <button className="btn-primary" onClick={runCorrect} disabled={loading}>
        {loading ? <><span className="spinner"/>Correcting...</> : <><Wrench size={16}/>Run Auto Correct</>}
      </button>

      {error && <div className="error-banner"><AlertTriangle size={16}/> {error}</div>}

      {result && (
        <>
          <div className="summary-grid">
            {[
              {label:'Corrections Applied', value:result.corrections?.length||0, color:'#22c55e'},
              {label:'Remaining Nulls', value:result.total_null_rows, color:'#f59e0b'},
              {label:'Total Rows', value:result.total_rows, color:'#6366f1'},
            ].map(s=>(
              <div className="summary-card" key={s.label} style={{'--accent':s.color}}>
                <span className="summary-val" style={{color:s.color}}>{s.value}</span>
                <span className="summary-label">{s.label}</span>
              </div>
            ))}
          </div>

          {result.corrections?.length > 0 && (
            <div className="corrections-list">
              <h3>Corrections Applied ({result.corrections.length})</h3>
              <div className="table-wrap">
                <table className="issues-table">
                  <thead><tr><th>Row</th><th>Column</th><th>Original</th><th>Corrected</th><th>Reason</th></tr></thead>
                  <tbody>{result.corrections.map((c,i)=>(
                    <tr key={i} className="row-auto">
                      <td>{c.row}</td>
                      <td><span className="col-badge">{c.column}</span></td>
                      <td><code>{c.original}</code></td>
                      <td><code className="green-code">{c.corrected}</code></td>
                      <td>{c.reason}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            </div>
          )}

          {result.null_rows?.length > 0 && (
            <div className="null-section">
              <h3>Remaining Empty Cells ({result.total_null_rows})</h3>
              <p className="tab-desc">Click a cell to fill it manually.</p>
              <div className="table-wrap">
                <table className="issues-table">
                  <thead><tr><th>Row</th><th>Column</th><th>Action</th></tr></thead>
                  <tbody>{result.null_rows.map((n,i)=>(
                    <tr key={i}>
                      <td>{n.row_index+1}</td>
                      <td><span className="col-badge">{n.column}</span></td>
                      <td>
                        {fillRow===i ? (
                          <div className="inline-fill">
                            <input value={fillVal} onChange={e=>setFillVal(e.target.value)} placeholder="Enter value" autoFocus/>
                            <button className="btn-sm-green" onClick={()=>fillNull(n.row_index,n.column)} disabled={fillLoading}>Save</button>
                            <button className="btn-sm-gray" onClick={()=>setFillRow(null)}>Cancel</button>
                          </div>
                        ) : (
                          <button className="btn-sm" onClick={()=>{setFillRow(i);setFillVal('');}}>Fill</button>
                        )}
                      </td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function DownloadTab() {
  const [fmt, setFmt] = useState('csv');
  const [loading, setLoading] = useState(false);

  const download = async () => {
    setLoading(true);
    try {
      const resp = await api.post('/csv/download/', { format:fmt }, { responseType:'blob' });
      const url = URL.createObjectURL(resp.data);
      const a = document.createElement('a'); a.href=url;
      a.download = `corrected_data.${fmt}`; a.click();
      URL.revokeObjectURL(url);
    } catch { alert('Download failed. Make sure you have uploaded and corrected a file first.'); }
    finally { setLoading(false); }
  };

  return (
    <div className="tab-content">
      <h2>Download Corrected File</h2>
      <p className="tab-desc">Download your corrected spreadsheet in your preferred format.</p>
      <div className="download-card">
        <FileSpreadsheet size={48} className="dl-icon"/>
        <h3>Export your data</h3>
        <div className="fmt-select">
          {['csv','xlsx'].map(f=>(
            <label key={f} className={`fmt-option ${fmt===f?'active':''}`}>
              <input type="radio" value={f} checked={fmt===f} onChange={()=>setFmt(f)}/> .{f.toUpperCase()}
            </label>
          ))}
        </div>
        <button className="btn-primary" onClick={download} disabled={loading}>
          {loading ? <span className="spinner"/> : <><Download size={16}/>Download {fmt.toUpperCase()}</>}
        </button>
      </div>
    </div>
  );
}

function FeedbackTab() {
  const [form, setForm] = useState({ message:'', rating:5 });
  const [done, setDone] = useState(false);
  const [loading, setLoading] = useState(false);

  const submit = async e => {
    e.preventDefault(); setLoading(true);
    try {
      await api.post('/feedback/', form);
      setDone(true);
    } catch { alert('Failed to submit feedback'); }
    finally { setLoading(false); }
  };

  if(done) return (
    <div className="tab-content center-content">
      <CheckCircle size={64} color="#22c55e"/>
      <h2>Thank you!</h2>
      <p>Your feedback has been submitted.</p>
      <button className="btn-primary" onClick={()=>setDone(false)}>Send Another</button>
    </div>
  );

  return (
    <div className="tab-content">
      <h2>Send Feedback</h2>
      <p className="tab-desc">Help us improve SheetFix with your thoughts.</p>
      <form onSubmit={submit} className="feedback-form">
        <div className="field">
          <label>Rating</label>
          <div className="star-row">
            {[1,2,3,4,5].map(n=>(
              <button type="button" key={n} className={`star ${form.rating>=n?'active':''}`}
                onClick={()=>setForm(f=>({...f,rating:n}))}>★</button>
            ))}
          </div>
        </div>
        <div className="field">
          <label>Message *</label>
          <textarea rows={5} value={form.message} onChange={e=>setForm(f=>({...f,message:e.target.value}))}
            placeholder="Tell us about your experience..." required/>
        </div>
        <button type="submit" className="btn-primary" disabled={loading}>
          {loading ? <span className="spinner"/> : <><MessageSquare size={16}/>Submit Feedback</>}
        </button>
      </form>
    </div>
  );
}

export default function Dashboard() {
  const [searchParams] = useSearchParams();
  const tab = searchParams.get('tab') || 'upload';

  const tabs = { upload:<UploadTab/>, correct:<CorrectTab/>, download:<DownloadTab/>, feedback:<FeedbackTab/> };

  return (
    <div className="app-layout">
      <Sidebar active={tab}/>
      <main className="main-content">
        {tabs[tab] || <UploadTab/>}
      </main>
    </div>
  );
}
