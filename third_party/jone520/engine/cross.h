// Cross two proof DAGs at EVERY shared value. No registers are assumed here.
// Included after the Apache-2.0 fleongg V2 engine adapter.
#pragma once
struct Edge {int to,rev,cap;};
struct Cut {
    vector<vector<Edge>> adj;vector<int> d,it,order;
    Cut(int n):adj(n),d(n),it(n),order(n){}
    void add(int u,int v,int w){
        if(u==v)return;
        int a=adj[u].size(),b=adj[v].size();
        adj[u].push_back({v,b,w});adj[v].push_back({u,a,0});
    }
    bool levels(){
        fill(d.begin(),d.end(),-1);d[0]=0;order[0]=0;int count=1;
        for(int i=0;i<count;i++){
            int u=order[i];
            for(auto&e:adj[u])if(e.cap&&d[e.to]<0){d[e.to]=d[u]+1;order[count++]=e.to;}
        }
        return d[1]>=0;
    }
    int augment(int u,int lim){
        if(u==1)return lim;
        for(int&i=it[u];i<(int)adj[u].size();++i){
            auto&e=adj[u][i];if(!e.cap||d[e.to]!=d[u]+1)continue;
            int r=augment(e.to,min(lim,e.cap));
            if(r){e.cap-=r;adj[e.to][e.rev].cap+=r;return r;}
        }
        return 0;
    }
    int solve(){
        int ans=0;
        while(levels()){
            fill(it.begin(),it.end(),0);
            while(int r=augment(0,100000000))ans+=r;
        }
        return ans;
    }
};
struct Node{u64 v,a,b;};
struct Graph{
    vector<u64> seq,ord;
    vector<Node> proof;
    int n=0,origin=-1,episodes=0;
    double reward=0;
    Graph()=default;
    Graph(GC& g,int source):origin(source){
        if(!g.buildSupport())abort();
        n=g.cost();
        for(int j=0;j<g.nal;j++){
            int x=g.que[j];if(g.isS[x])continue;
            u64 v=g.val[x],a=0,b=0;
            if(x!=g.one){
                int t=g.sup[x];if(t<0)abort();
                int l=g.ta[t],r=g.tb[t],z=g.tc[t];
                a=g.val[l==x?r:l];b=g.val[z==x?r:z];
            }
            seq.push_back(v);proof.push_back({v,a,b});
        }
        if(n!=(int)seq.size())abort();
        ord=seq;sort(ord.begin(),ord.end());
    }
    int dist(const Graph&g)const{
        int i=0,j=0,count=0;
        while(i<n&&j<g.n){
            if(ord[i]==g.ord[j]){++i;++j;++count;}
            else if(ord[i]<g.ord[j])++i;else ++j;
        }
        return min(n,g.n)-count;
    }
    bool has(u64 v)const{return binary_search(ord.begin(),ord.end(),v);}
};
struct Child{
    vector<u64> values,locks,ban;
    int fromA=0,fromB=0,common=0,ca=0,cb=0;
};
struct Splice {
    static constexpr int inf=10000000;
    unordered_map<u64,int> ix;
    vector<u64> keys={0,0};
    vector<int> mask,privateA,privateB,forceA,forceB;
    vector<pair<int,int>> implication;
    int index(u64 x){
        if(!x)return -1;
        auto it=ix.find(x);return it==ix.end()?-1:it->second;
    }
    Splice(const Graph&a,const Graph&b){
        ix.reserve(a.n+b.n);
        for(auto g:{&a,&b})for(u64 x:g->seq)if(!ix.count(x)){ix[x]=keys.size();keys.push_back(x);}
        mask.assign(keys.size(),0);
        for(auto x:a.seq)mask[ix[x]]|=1;
        for(auto x:b.seq)mask[ix[x]]|=2;
        for(int i=2;i<(int)keys.size();i++){
            if(mask[i]==1)privateA.push_back(i);
            if(mask[i]==2)privateB.push_back(i);
        }
        auto wire=[&](const Graph&g,int side){
            for(auto r:g.proof){
                int u=index(r.v);bool touched=false;
                for(u64 p:{r.a,r.b}){
                    int j=index(p);if(j<0||mask[j]!=side)continue;
                    implication.push_back(side==1?make_pair(u,j):make_pair(j,u));
                    touched=true;
                }
                if(touched&&mask[u]==3)(side==1?forceA:forceB).push_back(u);
            }
        };
        wire(a,1);wire(b,2);
    }
    Child one(Rng&rng,int noise,int pinned){
        Child out;
        if(forceA.empty()||forceB.empty())return out;
        Cut cut(keys.size());
        for(auto [u,v]:implication)cut.add(u,v,inf);
        // Source side buys A-private vertices, sink side buys B-private ones.
        auto weight=[&](){return 100+int(rng(noise*2+1))-noise;};
        for(int i:privateA)cut.add(i,1,weight());
        for(int i:privateB)cut.add(0,i,weight());
        vector<int> forced(keys.size(),0);
        for(int j=0;j<pinned;j++){
            int a=forceA[rng(forceA.size())],b=forceB[rng(forceB.size())];
            if(!forced[a]){cut.add(0,a,inf);forced[a]=1;}
            if(!forced[b]){cut.add(b,1,inf);forced[b]=2;}
        }
        if(cut.solve()>=inf)return {};
        for(int i=2;i<(int)keys.size();++i){
            bool a=cut.d[i]>=0;
            if(mask[i]==3){++out.common;out.ca+=a;out.cb+=!a;}
            else if(mask[i]!=(a?1:2))continue;
            else if(a)++out.fromA;else ++out.fromB;
            out.values.push_back(keys[i]);
        }
        if(!out.fromA||!out.fromB)return {};
        // Protect a few frontier vertices, not the whole ancestor closure.
        vector<u64> left,right;
        for(auto [u,v]:implication){
            if(mask[u]==3&&cut.d[u]>=0)left.push_back(keys[v]);
            if(mask[v]==3&&cut.d[v]<0)right.push_back(keys[u]);
        }
        for(auto p:{&right,&left}){
            const int n=min(4,1+int(p->size()/5));
            for(int i=0;i<n&&!p->empty();i++){
                u64 v=(*p)[rng(p->size())];
                if(find(out.locks.begin(),out.locks.end(),v)==out.locks.end())out.locks.push_back(v);
            }
        }
        return out;
    }
};
