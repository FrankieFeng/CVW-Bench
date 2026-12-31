package main
import("encoding/pem";"crypto/ecdsa";"crypto/sha256";"crypto/rand";"encoding/json";"crypto/tls";"crypto/x509";"google.golang.org/grpc/credentials";"os";"fmt";"net";"context";"time";"sync";"google.golang.org/grpc";"chainmaker.org/chainmaker/pb-go/v2/api";"chainmaker.org/chainmaker/pb-go/v2/common";"chainmaker.org/chainmaker/pb-go/v2/txpool")
type entry struct{Params map[string]string}; var targets []entry;var key *ecdsa.PrivateKey;var index int
type proxy struct{api.UnimplementedRpcNodeServer; c api.RpcNodeClient;mu sync.Mutex; ids *os.File}
func(p *proxy)SendRequest(ctx context.Context,r *common.TxRequest)(*common.TxResponse,error){
 if r.Payload.TxType==common.TxType_QUERY_CONTRACT{return p.c.SendRequest(ctx,r)}
 p.mu.Lock(); idx:=index;index++;fmt.Fprintln(p.ids,r.Payload.TxId,time.Now().UnixNano());p.mu.Unlock()
 if key!=nil{if r.Payload.ContractName!=os.Getenv("CONTRACT")||r.Payload.Method!=os.Getenv("METHOD")||r.Payload.ChainId!="chain1"{return nil,fmt.Errorf("scope")}
 if idx>=len(targets){return nil,fmt.Errorf("overrun")}
 for _,pair:=range r.Payload.Parameters{v,ok:=targets[idx].Params[pair.Key];if !ok{return nil,fmt.Errorf("unknown key")};pair.Value=[]byte(v)}
 b,err:=r.Payload.Marshal();if err!=nil{return nil,err};h:=sha256.Sum256(b)
 r.Sender.Signature,err=ecdsa.SignASN1(rand.Reader,key,h[:]);if err!=nil{return nil,err}
 }
 x,e:=p.c.SendRequest(ctx,r);fmt.Println(r.Payload.TxId,time.Now().UnixNano(),e==nil&&x.Code==0);return x,e
}
func main(){p0:=os.Args[1];if data,err:=os.ReadFile("dynamic.json");err==nil{
 if json.Unmarshal(data,&targets)!=nil||fmt.Sprint(len(targets))!=os.Getenv("COUNT"){panic("fixture")}
 src,_:=os.ReadFile(p0+"/user/admin1/admin1.sign.key");block,_:=pem.Decode(src)
 key,err=x509.ParseECPrivateKey(block.Bytes);if err!=nil{v,e:=x509.ParsePKCS8PrivateKey(block.Bytes);if e!=nil{panic(e)};key=v.(*ecdsa.PrivateKey)}
 };cert,e:=tls.LoadX509KeyPair(p0+"/user/admin1/admin1.tls.crt",p0+"/user/admin1/admin1.tls.key");if e!=nil{panic(e)};pool:=x509.NewCertPool();ca,_:=os.ReadFile(p0+"/ca/wx-org1.chainmaker.org/ca.crt");if !pool.AppendCertsFromPEM(ca){panic("ca")};c,e:=grpc.Dial("127.0.0.1:22501",grpc.WithTransportCredentials(credentials.NewTLS(&tls.Config{RootCAs:pool,Certificates:[]tls.Certificate{cert},ServerName:"chainmaker.org"})),grpc.WithDefaultCallOptions(grpc.MaxCallSendMsgSize(128<<20)));if e!=nil{panic(e)}
 l,e:=net.Listen("tcp","127.0.0.1:12301");if e!=nil{panic(e)}
 f,_:=os.Create("ids");p:=&proxy{c:api.NewRpcNodeClient(c),ids:f};s:=grpc.NewServer(grpc.MaxRecvMsgSize(128<<20));api.RegisterRpcNodeServer(s,p)
 go func(){o,_:=os.Create("pool");for{time.Sleep(time.Second);x,e:=p.c.GetPoolStatus(context.Background(),&txpool.GetPoolStatusRequest{ChainId:"chain1"});if e!=nil{fmt.Fprintln(os.Stderr,e)};if e==nil{fmt.Fprintln(o,time.Now().UnixNano(),x.CommonTxNumInQueue+x.CommonTxNumInPending)}}}()
 panic(s.Serve(l))}
