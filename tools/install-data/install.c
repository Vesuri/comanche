/* Native, bounded installer for Comanche Maximum Overkill (NovaLogic, 1992): the game
 * files from the user's three 1.44 MB floppies, given as a drawer with disk1.img to
 * disk3.img (FAT12 images) or with the files OVERKILL.000, .001 and .002 copied from
 * them.
 *
 * It installs as the original INSTALL.BAT does: OVERKILL.000+.001+.002 joined, the
 * LHA self-extracting archive behind its DOS stub, every member (-lh5- or -lh0-)
 * written. The port's configuration (Sound Blaster at 220h, IRQ 7, DMA 1, AdLib music)
 * is the shipped COMANCHE.CFG, so SOUNDSET is not needed. Every member written is
 * checked by SHA-256 against the original installer's files and every volume against the
 * disks' (hashes.h), so a damaged or different disk set is refused. Not installed: disk
 * 1's DOS installer and its files (INSTALL.BAT, LHA.EXE, LHA.DOC, COPYR.EXE, READ.ME).
 * Destination must be new; on any failure the files created are removed. */
#include "io.h"
#include "sha256.h"
#include "hashes.h"
#include <string.h>

#define VOLUMES 3
#define MEMBERS 92
#define MAX_FILE 1048576UL      /* a member: the largest is C2.DTA, 812,397 B */
#define STUB 1636UL             /* the archive's first header, behind the DOS stub */

/* Volume n (0..2) is OVERKILL.00n, on disk 3-n. */
typedef struct { File f; int open; uint32_t data; uint16_t fat[2880]; unsigned clusters; } Disk;
static Disk image[VOLUMES];
static int images;
static struct {
    File f; int open; Disk *d;            /* d: on an image, else a copied file */
    unsigned cluster; uint32_t size, got; /* got: bytes of the volume consumed */
    SHA256 sha;
} vol;
static unsigned current;
static unsigned char buf[512];
static unsigned have, at;
static char created[MEMBERS + 1][16];
static unsigned count;

static uint32_t le32(const unsigned char *p)
{ return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24; }
static unsigned le16(const unsigned char *p) { return p[0]|(unsigned)p[1]<<8; }
static int eq(const char *a, const char *b) { return strlen(a)==strlen(b) && !memcmp(a,b,strlen(a)); }
static int path(char *out, const char *dir, const char *name)
{
    unsigned n=strlen(dir), m=strlen(name);
    if(!n || n+m+2>512) return 0;
    memcpy(out,dir,n); if(out[n-1]!=':' && out[n-1]!='/') out[n++]='/';
    memcpy(out+n,name,m+1); return 1;
}
static const Hash *find(const Hash *t, unsigned n, const char *name)
{
    unsigned k;
    for(k=0;k<n;k++) if(eq(t[k].name,name)) return &t[k];
    return 0;
}
static int hashed(const Hash *h, const unsigned char *p, uint32_t n)
{
    SHA256 s; unsigned char out[32];
    if(!h) return 0;
    sha_init(&s); sha_update(&s,p,n); sha_final(&s,out);
    return !memcmp(out,h->sha,32);
}

/* FAT12 image of one 1.44 MB disk: the first FAT and where the data starts. */
static int open_image(Disk *d, const char *source, unsigned n)
{
    static char lower[]="disk0.img", upper[]="Disk0.img", ima[]="Disk0.ima";
    static unsigned char b[512*9];
    char target[512];
    unsigned bps, spc, reserved, fats, roots, spf, k;
    lower[4]=upper[4]=ima[4]=(char)('1'+n);
    if(!(path(target,source,upper) && io_open(&d->f,target,0)) && !(path(target,source,lower) && io_open(&d->f,target,0))
       && !(path(target,source,ima) && io_open(&d->f,target,0))) return 0;
    d->open=1;
    if(!io_read(&d->f,b,512)) return 0;
    bps=le16(b+11); spc=b[13]; reserved=le16(b+14); fats=b[16]; roots=le16(b+17); spf=le16(b+22);
    if(bps!=512 || spc!=1 || !reserved || fats<1 || fats>2 || roots!=224 || spf!=9) return 0;
    d->data=(reserved+fats*spf)*512UL+roots*32UL;
    if(!io_seek(&d->f,reserved*512UL) || !io_read(&d->f,b,spf*512)) return 0;
    d->clusters=(unsigned)((d->f.size-d->data)/512);
    if(d->clusters>2878) return 0;
    for(k=0;k<d->clusters+2;k++) {
        unsigned e=k+k/2;
        d->fat[k]=(uint16_t)(k&1?le16(b+e)>>4:le16(b+e)&0xfff);
    }
    return 1;
}

/* Volume n opened for reading from its start: its size, 0 when missing. */
static uint32_t open_volume(const char *source, unsigned n)
{
    static char name[]="OVERKILL.000";
    char target[512];
    name[11]=(char)('0'+n);
    memset(&vol,0,sizeof vol);
    sha_init(&vol.sha);
    if(images) {
        static unsigned char root[224*32];
        Disk *d=&image[VOLUMES-1-n];
        unsigned k;
        if(!io_seek(&d->f,d->data-sizeof root) || !io_read(&d->f,root,sizeof root)) return 0;
        for(k=0;k<224;k++) if(!memcmp(root+32*k,name,8) && !memcmp(root+32*k+8,name+9,3) && !(root[32*k+11]&0x18)) break;
        if(k==224) return 0;
        vol.d=d; vol.size=le32(root+32*k+28); vol.cluster=le16(root+32*k+26);
        return vol.size;
    }
    if(!path(target,source,name) || !io_open(&vol.f,target,0)) return 0;
    vol.open=1; vol.size=vol.f.size;
    return vol.size;
}
static void close_volume(void) { if(vol.open) io_close(&vol.f); vol.open=0; }

/* The joined archive as a byte stream: up to 512 bytes of the current volume into buf;
 * 0 at the end of the last volume or on a read error (err set). */
static int err;
static const char *source_drawer;
static unsigned refill(void)
{
    uint32_t n;
    while(vol.got==vol.size) {
        unsigned char sha[32];
        const Hash *h;
        static char name[]="diskN/OVERKILL.00N";
        if(current>=VOLUMES) return 0;
        sha_final(&vol.sha,sha);
        name[4]=(char)('3'-current); name[17]=(char)('0'+current);
        h=find(disk,sizeof disk/sizeof *disk,name);
        close_volume();
        if(!h || memcmp(sha,h->sha,32)) { err=1; io_message("A disk is damaged or not from this release:"); io_message(name); return 0; }
        if(++current==VOLUMES) return 0;
        if(!open_volume(source_drawer,current)) { err=1; io_message("A volume went missing: OVERKILL.00x."); return 0; }
    }
    n=vol.size-vol.got; if(n>512) n=512;
    if(vol.d) {
        Disk *d=vol.d;
        if(vol.cluster<2 || vol.cluster>=d->clusters+2 || !io_seek(&d->f,d->data+(vol.cluster-2)*512UL)
           || !io_read(&d->f,buf,n)) { err=1; return 0; }
        vol.cluster=d->fat[vol.cluster];
        if(vol.got+n==vol.size && vol.cluster<0xff8) { err=1; return 0; }
    } else if(!io_read(&vol.f,buf,n)) { err=1; return 0; }
    sha_update(&vol.sha,buf,n);
    vol.got+=n;
    return (unsigned)n;
}
static int next_byte(void)
{
    if(at==have) { at=0; have=refill(); if(!have) return -1; }
    return buf[at++];
}
static int bytes(unsigned char *p, uint32_t n)
{
    while(n--) { int c=next_byte(); if(c<0) return 0; *p++=(unsigned char)c; }
    return 1;
}

/* -lh5-: an 8 KiB window, blocks of canonical Huffman codes (MSB first): the code
 * lengths' code (NT 19), the characters and lengths (NC 510), the positions (NP 14). */
#define NC 510
#define NT 19
#define NP 14
static uint32_t packed;     /* compressed bytes left of the member */
static uint32_t bitbuf;
static unsigned bitcount;
static int bit(void)
{
    if(!bitcount) {
        int c=0;
        if(packed) { packed--; c=next_byte(); if(c<0) { err=1; c=0; } }
        bitbuf=(uint32_t)c; bitcount=8;
    }
    bitcount--;
    return (int)(bitbuf>>bitcount)&1;
}
static unsigned bits(unsigned n) { unsigned v=0; while(n--) v=v<<1|(unsigned)bit(); return v; }

typedef struct { uint16_t count[17], symbol[NC]; int single; } Code;
static int build(Code *h, const unsigned char *len, unsigned n)
{
    uint16_t offs[17]; unsigned k; int left=1;
    memset(h->count,0,sizeof h->count); h->single=-1;
    for(k=0;k<n;k++) { if(len[k]>16) return 0; h->count[len[k]]++; }
    for(k=1;k<=16;k++) { left<<=1; left-=h->count[k]; if(left<0) return 0; }
    offs[1]=0;
    for(k=1;k<16;k++) offs[k+1]=(uint16_t)(offs[k]+h->count[k]);
    for(k=0;k<n;k++) if(len[k]) h->symbol[offs[len[k]]++]=(uint16_t)k;
    return left==0 || offs[16]+h->count[16]==1;   /* complete, or one code of length 1 */
}
static int decode(const Code *h)
{
    int code=0, first=0, index=0; unsigned l;
    if(h->single>=0) return h->single;
    for(l=1;l<=16;l++) {
        int c=h->count[l];
        code|=bit();
        if(code-c<first) return h->symbol[index+(code-first)];
        index+=c; first+=c; first<<=1; code<<=1;
    }
    return -1;
}
static unsigned char lens[NC];
static Code tcode, ccode, pcode;
static int pt_lengths(Code *h, unsigned nn, unsigned nbit, int special)
{
    unsigned n=bits(nbit), k=0;
    if(!n) { h->single=(int)bits(nbit); memset(h->count,0,sizeof h->count); return h->single<(int)nn; }
    if(n>nn) return 0;
    memset(lens,0,nn);
    while(k<n) {
        unsigned c=bits(3);
        if(c==7) while(bit()) if(++c>16) return 0;
        lens[k++]=(unsigned char)c;
        if((int)k==special) { unsigned z=bits(2); while(z-- && k<nn) lens[k++]=0; }
    }
    return build(h,lens,nn);
}
static int c_lengths(void)
{
    unsigned n=bits(9), k=0;
    if(!n) { ccode.single=(int)bits(9); memset(ccode.count,0,sizeof ccode.count); return ccode.single<NC; }
    if(n>NC) return 0;
    memset(lens,0,NC);
    while(k<n) {
        int c=decode(&tcode);
        if(c<0) return 0;
        if(c<=2) {
            unsigned z=c==0?1:c==1?bits(4)+3:bits(9)+20;
            if(z>n-k) return 0;
            while(z--) lens[k++]=0;
        } else lens[k++]=(unsigned char)(c-2);
    }
    return build(&ccode,lens,NC);
}
static int lh5(unsigned char *out, uint32_t size)
{
    uint32_t got=0; unsigned block=0;
    bitcount=0;
    while(got<size) {
        int c;
        if(!block) {
            block=bits(16);
            if(!block || !pt_lengths(&tcode,NT,5,3) || !c_lengths() || !pt_lengths(&pcode,NP,4,-1)) return 0;
        }
        block--;
        c=decode(&ccode);
        if(c<0 || err) return 0;
        if(c<256) out[got++]=(unsigned char)c;
        else {
            uint32_t len=(uint32_t)c-256+3, dist;
            int p=decode(&pcode);
            if(p<0) return 0;
            dist=p>1?(1UL<<(p-1))+bits((unsigned)p-1):(uint32_t)p;
            dist++;
            if(dist>got || len>size-got) return 0;
            while(len--) { out[got]=out[got-dist]; got++; }
        }
    }
    if(packed>1) return 0;                  /* the encoder's last partial byte at most */
    while(packed) { packed--; if(next_byte()<0) return 0; }
    return !err;
}

static int write_file(const char *dest, const char *name, const unsigned char *p, uint32_t n)
{
    File f={0}; char target[512];
    if(!path(target,dest,name) || io_exists(target) || !io_open(&f,target,1)) return 0;
    memcpy(created[count++],name,strlen(name)+1);
    if(!io_write(&f,p,n)) { io_close(&f); return 0; }
    return io_close(&f);
}

int install_data(const char *source, const char *dest, const char *temp)
{
    static unsigned char *out;
    unsigned char h[64];
    char target[512], name[13];
    unsigned k, files=0;
    uint32_t skip;
    int ok=0;
    (void)temp; count=0; images=0; current=0; have=at=0; err=0; source_drawer=source;
    memset(&vol,0,sizeof vol);
    if(io_exists(dest)) { io_message("Destination exists; refusing to replace files."); return 20; }
    out=io_alloc(MAX_FILE);
    if(!out) { io_message("Not enough memory: the installer needs 1 MB."); goto done; }
    io_message("Checking the Comanche disks...");
    if(!path(target,source,"OVERKILL.000") || !io_exists(target)) {
        for(k=0;k<VOLUMES;k++) if(!open_image(&image[k],source,k)) {
            io_message("Disk images or files missing. Need disk1.img to disk3.img, or OVERKILL.000, .001 and .002 in one drawer.");
            goto done;
        }
        images=1;
    }
    if(!open_volume(source,0)) { io_message("OVERKILL.000 is missing: it is on disk 3."); goto done; }
    for(skip=0;skip<STUB;skip++) if(next_byte()<0) goto bad;
    if(!io_mkdir(dest)) { io_message("Cannot create the destination drawer."); goto done; }
    memcpy(created[count++],"",1);
    io_message("Installing Comanche...");
    for(;;) {
        uint32_t size, comp;
        unsigned hs, sum, j, n;
        int c=next_byte();
        if(io_cancelled()) goto done;
        if(c<=0) {                                        /* a 0 size ends the archive */
            if(c<0 || err || next_byte()>=0) goto bad;    /* ...at the last volume's end */
            break;
        }
        hs=(unsigned)c;
        if(hs<23 || hs>sizeof h-1 || !bytes(h,hs+1)) goto bad;
        for(sum=0,j=1;j<=hs;j++) sum+=h[j];
        n=h[20];
        if((sum&255)!=h[0] || h[19]!=0 || n<1 || n>12 || hs!=22+n || memcmp(h+1,"-lh",3) || h[5]!='-') goto bad;
        comp=le32(h+6); size=le32(h+10);
        memcpy(name,h+21,n); name[n]=0;
        for(j=0;j<n;j++) if(!((name[j]>='A' && name[j]<='Z') || (name[j]>='0' && name[j]<='9') || name[j]=='.' || name[j]=='_')) goto bad;
        if(size>MAX_FILE || files>=MEMBERS) goto bad;
        if(h[4]=='0') { if(comp!=size || !bytes(out,size)) goto bad; }
        else if(h[4]=='5') { packed=comp; if(!lh5(out,size)) goto bad; }
        else goto bad;
        if(!hashed(find(installed,sizeof installed/sizeof *installed,name),out,size)) {
            io_message("Unpacking failed:"); io_message(name); goto done;
        }
        if(!write_file(dest,name,out,size)) { io_message("Write failed:"); io_message(name); goto done; }
        files++;
    }
    if(current!=VOLUMES || err) goto bad;    /* every volume read to its end and hashed */
    if(files!=MEMBERS) { io_message("Unexpected file count in the archive."); goto done; }
    ok=1; io_message("Installed the 92 Comanche files.");
    goto done;
bad:
    if(!err) io_message("The archive on the disks is damaged or not from this release.");
done:
    close_volume();
    for(k=0;k<VOLUMES;k++) if(image[k].open) { io_close(&image[k].f); image[k].open=0; }
    io_free(out); out=0;
    if(!ok) {
        while(count) {
            --count;
            if(!created[count][0]) io_remove(dest);
            else if(path(target,dest,created[count])) io_remove(target);
        }
        io_message("Installation failed or cancelled; existing installations were not changed.");
    }
    return ok?0:20;
}
